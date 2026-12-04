from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")  # Guarda las imágenes sin abrir ventanas interactivas
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FormatStrFormatter

try:
    import folium
    import branca.colormap as cm

    FOLIUM_DISPONIBLE = True
except ImportError:
    FOLIUM_DISPONIBLE = False


# --- CONFIGURACIÓN ---
CSV_ENTRADA = Path("tools/Pruebas_campo/resultados_ruta_lora.csv")
DIR_SALIDA = Path("tools/Pruebas_campo/reporte_ruta")
ANCHO_TRAMO_M = 200
# Opcional: fija (lat, lon) exactos del receptor si los conoces; None usa el punto más cercano a casa del CSV
CASA_COORDS = None


def preparar_datos(ruta_csv: Path):
    df = pd.read_csv(ruta_csv)
    df["timestamp"] = pd.to_datetime(df["timestamp"])

    # Ordenar por SEQ para calcular pérdidas reales aunque algún POST llegara desordenado
    df = df.sort_values("seq").reset_index(drop=True)
    df["seq_diff"] = df["seq"].diff().fillna(1)
    df["lost_before"] = (df["seq_diff"] - 1).clip(lower=0).astype(int)

    # Asegurar columna rssi_valido limpia
    if "rssi_valido" not in df.columns:
        df["rssi_valido"] = df["rssi"].where((df["rssi"] > -150) & (df["rssi"] < 0))
    else:
        df["rssi_valido"] = df["rssi_valido"].where(
            (df["rssi_valido"] > -150) & (df["rssi_valido"] < 0)
        )

    df_gps = df.dropna(subset=["lat", "lon", "distancia_m"]).copy()

    max_dist = int(np.ceil(df_gps["distancia_m"].max() / ANCHO_TRAMO_M) * ANCHO_TRAMO_M)
    bins = list(range(0, max_dist + ANCHO_TRAMO_M, ANCHO_TRAMO_M))
    labels = [f"{bins[i]}–{bins[i + 1]}" for i in range(len(bins) - 1)]
    df_gps["tramo"] = pd.cut(
        df_gps["distancia_m"], bins=bins, labels=labels, right=True, include_lowest=True
    )

    resumen = []
    for lbl in labels:
        sub = df_gps[df_gps["tramo"] == lbl]
        if sub.empty:
            continue
        rec = len(sub)
        lost = int(sub["lost_before"].sum())
        exp = rec + lost
        pdr = (rec / exp * 100.0) if exp > 0 else np.nan
        rssi_ok = sub["rssi_valido"].dropna()
        resumen.append(
            {
                "tramo_m": lbl,
                "recibidos": rec,
                "perdidos": lost,
                "esperados": exp,
                "pdr_pct": round(pdr, 2),
                "rssi_prom": round(rssi_ok.mean(), 2) if not rssi_ok.empty else np.nan,
                "rssi_mediana": round(rssi_ok.median(), 2) if not rssi_ok.empty else np.nan,
                "rssi_std": round(rssi_ok.std(), 2) if len(rssi_ok) > 1 else 0.0,
                "rssi_min": int(rssi_ok.min()) if not rssi_ok.empty else np.nan,
                "rssi_max": int(rssi_ok.max()) if not rssi_ok.empty else np.nan,
            }
        )

    df_bins = pd.DataFrame(resumen)
    return df, df_gps, df_bins, max_dist


def ajustar_log_distancia(df_gps: pd.DataFrame, dist_min: float = 20.0):
    val = df_gps.dropna(subset=["rssi_valido"])
    val = val[val["distancia_m"] >= dist_min]
    slope, intercept = np.polyfit(np.log10(val["distancia_m"]), val["rssi_valido"], 1)
    n_exp = -slope / 10.0
    return slope, intercept, n_exp


def graficar_rssi_distancia(df_gps: pd.DataFrame, salida: Path):
    val = df_gps.dropna(subset=["rssi_valido"])
    slope, intercept, n_exp = ajustar_log_distancia(df_gps)
    piso = int(val["rssi_valido"].min())

    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=150)
    sc = ax.scatter(
        val["distancia_m"],
        val["rssi_valido"],
        c=val["rssi_valido"],
        cmap="RdYlGn",
        vmin=-110,
        vmax=-30,
        s=26,
        alpha=0.85,
        edgecolors="none",
        label="Paquetes recibidos",
    )
    d_grid = np.linspace(20, val["distancia_m"].max(), 250)
    ax.plot(
        d_grid,
        intercept + slope * np.log10(d_grid),
        color="#1b3b6f",
        lw=2.0,
        linestyle="--",
        label=f"Ajuste log-distancia (n ≈ {n_exp:.2f}, d ≥ 20 m)",
    )
    ax.axhline(piso, color="#c0392b", lw=1.2, linestyle=":", label=f"Piso observado ({piso} dBm)")

    cbar = plt.colorbar(sc, ax=ax, pad=0.02)
    cbar.set_label("RSSI (dBm)")
    ax.set_title("Atenuación de señal LoRa: RSSI vs. Distancia", fontsize=12.5, fontweight="bold")
    ax.set_xlabel("Distancia en línea recta al receptor (m)")
    ax.set_ylabel("RSSI (dBm)")
    ax.set_ylim(piso - 8, max(-5, int(val["rssi_valido"].max()) + 5))
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", frameon=True)
    fig.tight_layout()
    fig.savefig(salida, dpi=150)
    plt.close(fig)


def graficar_pdr_tramos(df_bins: pd.DataFrame, salida: Path):
    colores = [
        "#2e8b57" if p >= 95 else "#e69f00" if p >= 85 else "#d9534f"
        for p in df_bins["pdr_pct"]
    ]
    fig, ax = plt.subplots(figsize=(9.5, 5.0), dpi=150)
    bars = ax.bar(
        df_bins["tramo_m"],
        df_bins["pdr_pct"],
        color=colores,
        edgecolor="#333333",
        linewidth=0.7,
        alpha=0.9,
    )
    for bar, row in zip(bars, df_bins.itertuples()):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            row.pdr_pct + 1.5,
            f"{row.pdr_pct:.1f}%\n({row.recibidos}/{row.esperados})",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
        )
    ax.set_title("Tasa de Entrega de Paquetes (PDR) por tramo de distancia", fontsize=12.5, fontweight="bold")
    ax.set_xlabel("Tramo de distancia al receptor (m)")
    ax.set_ylabel("PDR (%)")
    ax.set_ylim(0, 118)
    ax.tick_params(axis="x", rotation=20)
    ax.grid(True, axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(salida, dpi=150)
    plt.close(fig)


def graficar_boxplot_rssi(df_gps: pd.DataFrame, df_bins: pd.DataFrame, salida: Path):
    tramos = df_bins["tramo_m"].tolist()
    datos = [
        df_gps.loc[df_gps["tramo"] == t, "rssi_valido"].dropna().values for t in tramos
    ]
    colores = [
        "#2e8b57" if p >= 95 else "#e69f00" if p >= 85 else "#d9534f"
        for p in df_bins["pdr_pct"]
    ]
    piso = int(df_gps["rssi_valido"].min())

    fig, ax = plt.subplots(figsize=(9.5, 5.0), dpi=150)
    bp = ax.boxplot(
        datos,
        patch_artist=True,
        medianprops=dict(color="#111111", linewidth=1.6),
        flierprops=dict(marker="o", markersize=4, alpha=0.55),
    )
    for patch, color in zip(bp["boxes"], colores):
        patch.set_facecolor(color)
        patch.set_alpha(0.65)

    ax.set_xticks(range(1, len(tramos) + 1))
    ax.set_xticklabels(tramos, rotation=20)
    ax.axhline(piso, color="#c0392b", lw=1.2, linestyle=":", label=f"Piso observado ({piso} dBm)")
    ax.set_title("Distribución de RSSI por tramo de distancia", fontsize=12.5, fontweight="bold")
    ax.set_xlabel("Tramo de distancia (m)")
    ax.set_ylabel("RSSI (dBm)")
    ax.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", frameon=True)
    fig.tight_layout()
    fig.savefig(salida, dpi=150)
    plt.close(fig)


def graficar_evolucion_temporal(df: pd.DataFrame, salida: Path):
    df_t = df.sort_values("timestamp").copy()

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11, 6.8), dpi=150, sharex=True, gridspec_kw={"height_ratios": [2.2, 1.0]}
    )

    # Arriba: RSSI y distancia
    l1 = ax1.plot(
        df_t["timestamp"], df_t["rssi_valido"], color="#1f77b4", lw=1.4, label="RSSI (dBm)"
    )
    ax1.set_ylabel("RSSI (dBm)", color="#1f77b4")
    ax1.tick_params(axis="y", labelcolor="#1f77b4")
    ax1.grid(True, linestyle="--", alpha=0.35)

    ax1_r = ax1.twinx()
    l2 = ax1_r.plot(
        df_t["timestamp"],
        df_t["distancia_m"],
        color="#d95f02",
        lw=1.4,
        linestyle="--",
        alpha=0.85,
        label="Distancia al receptor (m)",
    )
    ax1_r.set_ylabel("Distancia (m)", color="#d95f02")
    ax1_r.tick_params(axis="y", labelcolor="#d95f02")

    lineas = l1 + l2
    etiquetas = [l.get_label() for l in lineas]
    ax1.legend(lineas, etiquetas, loc="upper left", frameon=True)
    ax1.set_title("Evolución temporal de señal, distancia y paquetes perdidos", fontsize=12.5, fontweight="bold")

    # Abajo: ráfagas de pérdida
    perdidas = df_t[df_t["lost_before"] > 0]
    ax2.bar(
        perdidas["timestamp"],
        perdidas["lost_before"],
        width=0.00018,
        color="#c0392b",
        alpha=0.85,
        label="Paquetes perdidos antes del SEQ",
    )
    ax2.set_ylabel("Paquetes perdidos")
    ax2.set_xlabel("Hora local")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax2.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax2.legend(loc="upper right", frameon=True)

    fig.tight_layout()
    fig.savefig(salida, dpi=150)
    plt.close(fig)


def graficar_panel_resumen(df_gps: pd.DataFrame, df_bins: pd.DataFrame, salida: Path):
    val = df_gps.dropna(subset=["rssi_valido"])
    slope, intercept, n_exp = ajustar_log_distancia(df_gps)
    piso = int(val["rssi_valido"].min())
    tramos = df_bins["tramo_m"].tolist()
    colores = [
        "#2e8b57" if p >= 95 else "#e69f00" if p >= 85 else "#d9534f"
        for p in df_bins["pdr_pct"]
    ]

    fig, axes = plt.subplots(2, 2, figsize=(14, 9.6), dpi=150)
    plt.subplots_adjust(hspace=0.38, wspace=0.38, top=0.91)

    # 1. RSSI vs Distancia
    ax1 = axes[0, 0]
    ax1.scatter(
        val["distancia_m"], val["rssi_valido"],
        c=val["rssi_valido"], cmap="RdYlGn", vmin=-110, vmax=-30, s=20, alpha=0.85
    )
    d_grid = np.linspace(20, val["distancia_m"].max(), 200)
    ax1.plot(d_grid, intercept + slope * np.log10(d_grid), "#1b3b6f", lw=2, ls="--", label=f"n ≈ {n_exp:.2f}")
    ax1.axhline(piso, color="#c0392b", lw=1.1, ls=":", label=f"Piso ({piso} dBm)")
    ax1.set_title("RSSI vs. Distancia", fontweight="bold")
    ax1.set_xlabel("Distancia (m)")
    ax1.set_ylabel("RSSI (dBm)")
    ax1.grid(True, ls="--", alpha=0.35)
    ax1.legend(fontsize=8.5)

    # 2. PDR por tramo
    ax2 = axes[0, 1]
    bars = ax2.bar(tramos, df_bins["pdr_pct"], color=colores, edgecolor="#333", lw=0.6, alpha=0.9)
    for bar, row in zip(bars, df_bins.itertuples()):
        ax2.text(
            bar.get_x() + bar.get_width() / 2, row.pdr_pct + 1.5,
            f"{row.pdr_pct:.1f}%\n({row.recibidos}/{row.esperados})",
            ha="center", va="bottom", fontsize=7.8, fontweight="bold"
        )
    ax2.set_title("PDR por tramo de distancia", fontweight="bold")
    ax2.set_xlabel("Tramo (m)")
    ax2.set_ylabel("PDR (%)")
    ax2.set_ylim(0, 118)
    ax2.tick_params(axis="x", labelsize=8.5, rotation=20)
    ax2.grid(True, axis="y", ls="--", alpha=0.35)

    # 3. Trayectoria GPS
    ax3 = axes[1, 0]
    sc3 = ax3.scatter(
        val["lon"], val["lat"], c=val["rssi_valido"], cmap="RdYlGn", vmin=-110, vmax=-30, s=24, alpha=0.9
    )
    inicio = val.iloc[0]
    casa = val.loc[val["distancia_m"].idxmin()]
    ax3.scatter([inicio["lon"]], [inicio["lat"]], c="black", marker="^", s=80, zorder=5, label=f"Inicio ({inicio['distancia_m']:.0f} m)")
    ax3.scatter([casa["lon"]], [casa["lat"]], c="#1565c0", marker="*", s=135, zorder=5, label="Receptor / Casa")
    ax3.set_aspect(1.0 / np.cos(np.radians(val["lat"].mean())))
    ax3.xaxis.set_major_formatter(FormatStrFormatter("%.3f"))
    ax3.yaxis.set_major_formatter(FormatStrFormatter("%.3f"))
    ax3.tick_params(axis="x", labelsize=8, rotation=20)
    ax3.tick_params(axis="y", labelsize=8)
    cbar = plt.colorbar(sc3, ax=ax3, pad=0.04, fraction=0.046)
    cbar.set_label("RSSI (dBm)", fontsize=8.5)
    ax3.set_title("Recorrido GPS coloreado por RSSI", fontweight="bold")
    ax3.set_xlabel("Longitud (°)")
    ax3.set_ylabel("Latitud (°)")
    ax3.grid(True, ls="--", alpha=0.35)
    ax3.legend(loc="lower right", fontsize=8)

    # 4. Boxplot
    ax4 = axes[1, 1]
    datos = [df_gps.loc[df_gps["tramo"] == t, "rssi_valido"].dropna().values for t in tramos]
    bp = ax4.boxplot(
        datos, patch_artist=True,
        medianprops=dict(color="#111", lw=1.5),
        flierprops=dict(marker="o", markersize=3.5, alpha=0.5),
    )
    for patch, color in zip(bp["boxes"], colores):
        patch.set_facecolor(color)
        patch.set_alpha(0.65)
    ax4.set_xticks(range(1, len(tramos) + 1))
    ax4.set_xticklabels(tramos, rotation=20, fontsize=8.5)
    ax4.axhline(piso, color="#c0392b", lw=1.1, ls=":")
    ax4.set_title("Distribución de RSSI por tramo", fontweight="bold")
    ax4.set_xlabel("Tramo (m)")
    ax4.set_ylabel("RSSI (dBm)")
    ax4.grid(True, axis="y", ls="--", alpha=0.35)

    fig.suptitle("Resumen Prueba de Alcance LoRa en Terreno", fontsize=13.5, fontweight="bold")
    fig.savefig(salida, dpi=150, bbox_inches="tight")
    plt.close(fig)


def generar_mapa_interactivo(df_gps: pd.DataFrame, max_dist: int, salida_html: Path):
    if not FOLIUM_DISPONIBLE:
        print("AVISO: 'folium' no está instalado. Ejecuta 'pip install folium' para generar el mapa HTML.")
        return

    df_ord = df_gps.sort_values("timestamp").reset_index(drop=True)
    centro = [df_ord["lat"].mean(), df_ord["lon"].mean()]

    if CASA_COORDS is not None:
        casa_lat, casa_lon = CASA_COORDS
    else:
        fila_casa = df_ord.loc[df_ord["distancia_m"].idxmin()]
        casa_lat, casa_lon = float(fila_casa["lat"]), float(fila_casa["lon"])

    mapa = folium.Map(location=centro, zoom_start=15, tiles="OpenStreetMap")

    # Capas base alternativas (calle clara y satélite)
    folium.TileLayer("CartoDB positron", name="Mapa Claro").add_to(mapa)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri",
        name="Satélite (Esri)",
    ).add_to(mapa)

    colormap = cm.LinearColormap(
        colors=["#b2182b", "#ef8a62", "#fee08b", "#a1d99b", "#1b7837"],
        vmin=-110,
        vmax=-30,
        caption="RSSI recibido (dBm)",
    )
    colormap.add_to(mapa)

    # 1. Capa de anillos de distancia cada 200 m desde el receptor
    capa_anillos = folium.FeatureGroup(name="Anillos de distancia (cada 200 m)", show=True)
    for radio in range(ANCHO_TRAMO_M, max_dist + ANCHO_TRAMO_M, ANCHO_TRAMO_M):
        folium.Circle(
            location=[casa_lat, casa_lon],
            radius=radio,
            color="#3366cc",
            weight=1.2,
            dash_array="5, 5",
            fill=False,
            tooltip=f"Radio: {radio} m",
        ).add_to(capa_anillos)
    capa_anillos.add_to(mapa)

    # 2. Capa de línea de ruta
    capa_ruta = folium.FeatureGroup(name="Trayectoria GPS", show=True)
    coordenadas = df_ord[["lat", "lon"]].values.tolist()
    folium.PolyLine(coordenadas, color="#444444", weight=2.5, opacity=0.65).add_to(capa_ruta)
    capa_ruta.add_to(mapa)

    # 3. Capa de paquetes recibidos coloreados por RSSI
    capa_paquetes = folium.FeatureGroup(name="Paquetes LoRa (RSSI)", show=True)
    for row in df_ord.itertuples():
        rssi = row.rssi_valido
        color = colormap(max(-110, min(-30, rssi))) if pd.notna(rssi) else "#777777"
        popup_html = (
            f"<b>SEQ:</b> {row.seq}<br>"
            f"<b>Hora:</b> {row.timestamp.strftime('%H:%M:%S')}<br>"
            f"<b>RSSI:</b> {int(rssi) if pd.notna(rssi) else 'N/A'} dBm<br>"
            f"<b>Distancia:</b> {row.distancia_m:.1f} m<br>"
            f"<b>Perdidos previos:</b> {row.lost_before}"
        )
        folium.CircleMarker(
            location=[row.lat, row.lon],
            radius=5,
            color="#222222",
            weight=0.5,
            fill=True,
            fill_color=color,
            fill_opacity=0.9,
            popup=folium.Popup(popup_html, max_width=220),
            tooltip=f"SEQ {row.seq} | {int(rssi) if pd.notna(rssi) else 'N/A'} dBm | {row.distancia_m:.0f} m",
        ).add_to(capa_paquetes)
    capa_paquetes.add_to(mapa)

    # 4. Capa de ráfagas de pérdida (>= 2 paquetes perdidos seguidos)
    capa_perdidas = folium.FeatureGroup(name="Ráfagas de pérdida (≥ 2 paq.)", show=True)
    for row in df_ord[df_ord["lost_before"] >= 2].itertuples():
        folium.CircleMarker(
            location=[row.lat, row.lon],
            radius=9,
            color="#000000",
            weight=2,
            fill=True,
            fill_color="#d73027",
            fill_opacity=0.45,
            tooltip=f"Pérdida de {row.lost_before} paq. antes de SEQ {row.seq} ({row.distancia_m:.0f} m)",
        ).add_to(capa_perdidas)
    capa_perdidas.add_to(mapa)

    # Marcadores de inicio y receptor
    inicio = df_ord.iloc[0]
    folium.Marker(
        location=[inicio["lat"], inicio["lon"]],
        popup=f"<b>Inicio medición</b><br>{inicio['timestamp']}<br>Distancia: {inicio['distancia_m']:.1f} m",
        tooltip=f"Inicio ({inicio['distancia_m']:.0f} m)",
        icon=folium.Icon(color="black", icon="play", prefix="fa"),
    ).add_to(mapa)

    folium.Marker(
        location=[casa_lat, casa_lon],
        popup="<b>Nodo Receptor (Casa)</b>",
        tooltip="Receptor / Casa",
        icon=folium.Icon(color="blue", icon="home", prefix="fa"),
    ).add_to(mapa)

    folium.LayerControl(collapsed=False).add_to(mapa)
    mapa.save(str(salida_html))
    print(f"Mapa interactivo guardado en: {salida_html}")


def main():
    DIR_SALIDA.mkdir(parents=True, exist_ok=True)
    df, df_gps, df_bins, max_dist = preparar_datos(CSV_ENTRADA)

    seq_esperados = int(df["seq"].max() - df["seq"].min() + 1)
    pdr_global = df["seq"].nunique() / seq_esperados * 100.0

    print("=== RESUMEN GENERAL ===")
    print(f"Paquetes recibidos: {len(df)} / {seq_esperados} esperados (PDR global: {pdr_global:.2f}%)")
    print(f"Paquetes con GPS:   {len(df_gps)} / {len(df)}")
    print(f"Distancia máxima:   {df_gps['distancia_m'].max():.1f} m")
    print(f"RSSI (prom / med):  {df['rssi_valido'].mean():.1f} / {df['rssi_valido'].median():.1f} dBm\n")
    print(df_bins.to_string(index=False))

    df_bins.to_csv(DIR_SALIDA / "resumen_tramos.csv", index=False)
    graficar_rssi_distancia(df_gps, DIR_SALIDA / "01_rssi_vs_distancia.png")
    graficar_pdr_tramos(df_bins, DIR_SALIDA / "02_pdr_por_tramo.png")
    graficar_boxplot_rssi(df_gps, df_bins, DIR_SALIDA / "03_boxplot_rssi_tramos.png")
    graficar_evolucion_temporal(df, DIR_SALIDA / "04_evolucion_temporal.png")
    graficar_panel_resumen(df_gps, df_bins, DIR_SALIDA / "05_panel_resumen_tesis.png")
    generar_mapa_interactivo(df_gps, max_dist, DIR_SALIDA / "mapa_cobertura_lora.html")

    print(f"\nTodo listo en: {DIR_SALIDA.resolve()}")


if __name__ == "__main__":
    main()