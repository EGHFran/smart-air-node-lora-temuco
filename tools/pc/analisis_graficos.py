import os
from pathlib import Path
import pymysql
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# --- 1. CARGA DEL .env DESDE LA RAÍZ DEL PROYECTO ---
ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"

if ENV_PATH.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(ENV_PATH)
    except ImportError:
        # Lector simple si no está instalado python-dotenv
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
else:
    print(f"Aviso: no se encontró {ENV_PATH}")

# --- 2. CONFIGURACIÓN DE CONEXIÓN ---
DB_HOST = "127.0.0.1"
DB_PORT = 3308
DB_USER = os.getenv("DB_USER_RT") or "root"
DB_PASS = (
    os.getenv("DB_ROOT_PASSWORD")
    or os.getenv("GRAFANA_ADMIN_PASSWORD")
    or os.getenv("MYSQL_ROOT_PASSWORD")
    or ""
)
DB_NAME = "telemetria_iot6"



OUT_DIR = Path(__file__).resolve().parent / "resultados_graficos"
OUT_DIR.mkdir(exist_ok=True)

# --- 2. LECTURA DE DATOS DESDE MARIADB ---
conn = pymysql.connect(
    host=DB_HOST,
    port=DB_PORT,
    user=DB_USER,
    password=DB_PASS,
    database=DB_NAME,
    charset="utf8mb4",
)

query = """
SELECT timestamp, seq, pm1_0, pm2_5, pm10, temperatura, presion, humedad, rssi
FROM lecturas_raw
ORDER BY timestamp ASC;
"""
df = pd.read_sql(query, conn)
conn.close()

# Conversión de marcas de tiempo: UTC -> Hora local Chile (America/Santiago)
df["timestamp_utc"] = pd.to_datetime(df["timestamp"], utc=True)
df["timestamp_cl"] = df["timestamp_utc"].dt.tz_convert("America/Santiago")
df = df.set_index("timestamp_cl")

# Tratar código de fallo -999 como NaN en variables meteorológicas
for col in ["temperatura", "presion", "humedad"]:
    df.loc[df[col] <= -900, col] = np.nan

# --- 3. ESTADÍSTICAS DESCRIPTIVAS Y DATOS FALTANTES ---
vars_all = ["pm1_0", "pm2_5", "pm10", "temperatura", "presion", "humedad", "rssi"]

print("=" * 70)
print(f"BASE: {DB_NAME} | FILAS TOTALES: {len(df)}")
print(f"RANGO UTC:   {df['timestamp_utc'].min()}  ->  {df['timestamp_utc'].max()}")
print(f"RANGO CHILE: {df.index.min()}  ->  {df.index.max()}")
print("=" * 70)

print("\n1) LECTURAS VÁLIDAS Y DATOS FALTANTES POR VARIABLE:")
resumen_faltantes = pd.DataFrame({
    "validas": df[vars_all].notna().sum(),
    "faltantes": df[vars_all].isna().sum(),
    "pct_faltantes": (df[vars_all].isna().mean() * 100).round(2),
})
print(resumen_faltantes.to_string())

print("\n2) ESTADÍSTICAS DE PM2.5, PM10 Y METEOROLOGÍA:")
pcts = [0.25, 0.50, 0.75, 0.90, 0.95, 0.99]
stats = df[["pm1_0", "pm2_5", "pm10", "temperatura", "humedad", "presion"]].describe(percentiles=pcts).T
stats = stats[["count", "mean", "std", "min", "25%", "50%", "75%", "90%", "95%", "99%", "max"]].round(2)
print(stats.to_string())

# --- 4. SOBREPASOS NORMATIVOS Y EPISODIOS (> 50 µg/m³) ---
pm25 = df["pm2_5"].dropna()
n_total = len(pm25)
n_sobre_15 = (pm25 > 15).sum()
n_sobre_50 = (pm25 > 50).sum()
n_sobre_170 = (pm25 > 170).sum()

# Episodios instantáneos contiguos > 50 µg/m³ (un episodio termina si baja <= 50)
sobre_50 = pm25 > 50
inicios = sobre_50 & (~sobre_50.shift(1, fill_value=False))
id_ep = inicios.cumsum()
episodios = pm25[sobre_50].groupby(id_ep[sobre_50]).agg(
    inicio=lambda s: s.index.min(),
    fin=lambda s: s.index.max(),
    lecturas="count",
    pico_pm25="max",
)
episodios["duracion_min"] = ((episodios["fin"] - episodios["inicio"]).dt.total_seconds() / 60 + 5).round(0)
ep_15min = episodios[episodios["lecturas"] >= 3]  # al menos 15 min seguidos

# Promedio móvil de 24 horas (criterio normativo D.S. 12/2011)
pm25_24h = pm25.rolling("24h", min_periods=200).mean()
horas_24h_sobre_50 = (pm25_24h > 50).sum() * (5 / 60)

print("\n3) SOBREPASOS Y EPISODIOS DE PM2.5:")
print(f"Lecturas > 15 µg/m³ (OMS 24h):        {n_sobre_15} ({n_sobre_15/n_total*100:.2f} %)")
print(f"Lecturas > 50 µg/m³ (Alerta DS12):    {n_sobre_50} ({n_sobre_50/n_total*100:.2f} %)")
print(f"Lecturas > 170 µg/m³ (Emergencia):    {n_sobre_170} ({n_sobre_170/n_total*100:.2f} %)")
print(f"Episodios contiguos > 50 µg/m³ (todos):           {len(episodios)}")
print(f"Episodios contiguos > 50 µg/m³ (>= 15 min):       {len(ep_15min)}")
print(f"Máximo promedio móvil 24h:                        {pm25_24h.max():.2f} µg/m³")
print(f"Horas con promedio móvil 24h > 50 µg/m³:          {horas_24h_sobre_50:.1f} h")

if len(ep_15min) > 0:
    print("\nDetalle de episodios >= 15 min sobre 50 µg/m³:")
    print(ep_15min.to_string(index=False))

# --- 5. PERFIL HORARIO (HORA LOCAL CHILE) ---
df["hora"] = df.index.hour
perfil = df.groupby("hora")["pm2_5"].agg(
    media="mean",
    mediana="median",
    p25=lambda s: s.quantile(0.25),
    p75=lambda s: s.quantile(0.75),
    maximo="max",
).round(2)

print("\n4) PERFIL HORARIO DE PM2.5 (Hora local Chile):")
print(perfil.to_string())
print(f"Hora de mayor promedio: {perfil['media'].idxmax():02d}:00 ({perfil['media'].max():.2f} µg/m³)")
print(f"Hora de menor promedio: {perfil['media'].idxmin():02d}:00 ({perfil['media'].min():.2f} µg/m³)")

# --- 6. CORRELACIONES ---
corr_cols = ["pm2_5", "pm10", "temperatura", "humedad", "presion"]
corr_pearson = df[corr_cols].corr(method="pearson").round(3)
corr_spearman = df[corr_cols].corr(method="spearman").round(3)

print("\n5) MATRIZ DE CORRELACIÓN (PEARSON):")
print(corr_pearson.to_string())
print("\n6) MATRIZ DE CORRELACIÓN (SPEARMAN):")
print(corr_spearman.to_string())

# --- 7. GENERACIÓN DE LOS 4 GRÁFICOS (300 DPI) ---
plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3})

# Gráfico 1: Serie temporal de PM2,5
fig, ax = plt.subplots(figsize=(11, 4.2))
ax.plot(df.index, df["pm2_5"], color="#1f77b4", lw=0.9, label="PM2,5 (cada 5 min)")
ax.plot(pm25_24h.index, pm25_24h, color="#d62728", lw=1.6, label="Media móvil 24 h")
ax.axhline(50, color="#e6550d", ls="--", lw=1.2, label="Umbral Alerta D.S. 12/2011 (50 µg/m³)")
ax.axhline(15, color="#2ca02c", ls=":", lw=1.2, label="Guía diaria OMS 2021 (15 µg/m³)")
ax.set_title("Serie temporal de PM2,5 en línea base prolongada (telemetria_iot6)")
ax.set_xlabel("Fecha (hora local de Chile)")
ax.set_ylabel("PM2,5 (µg/m³)")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
ax.legend(loc="upper right", fontsize=8.5)
fig.tight_layout()
fig.savefig(os.path.join(OUT_DIR, "fig_6_6_serie_pm25.png"), dpi=300)
plt.close(fig)

# Gráfico 2: Histograma de PM2,5
fig, ax = plt.subplots(figsize=(7.5, 4.2))
ax.hist(pm25, bins=40, color="#4a86e8", edgecolor="white", alpha=0.85)
ax.axvline(pm25.mean(), color="#d62728", ls="-", lw=1.5, label=f"Media: {pm25.mean():.1f} µg/m³")
ax.axvline(pm25.median(), color="#2ca02c", ls="--", lw=1.5, label=f"Mediana: {pm25.median():.1f} µg/m³")
ax.axvline(50, color="#e6550d", ls=":", lw=1.6, label="Umbral Alerta (50 µg/m³)")
ax.set_title("Distribución de lecturas de PM2,5 (telemetria_iot6)")
ax.set_xlabel("PM2,5 (µg/m³)")
ax.set_ylabel("Frecuencia (lecturas)")
ax.legend(fontsize=9)
fig.tight_layout()
fig.savefig(os.path.join(OUT_DIR, "fig_6_6_histograma_pm25.png"), dpi=300)
plt.close(fig)

# Gráfico 3: Perfil horario de PM2,5
fig, ax = plt.subplots(figsize=(8.5, 4.2))
ax.fill_between(perfil.index, perfil["p25"], perfil["p75"], color="#4a86e8", alpha=0.22, label="Rango intercuartil (P25–P75)")
ax.plot(perfil.index, perfil["media"], marker="o", color="#1f77b4", lw=1.8, label="Media horaria")
ax.plot(perfil.index, perfil["mediana"], marker="s", ms=4, color="#2ca02c", ls="--", lw=1.4, label="Mediana horaria")
ax.axhline(50, color="#e6550d", ls=":", lw=1.2, label="Umbral Alerta (50 µg/m³)")
ax.set_xticks(range(0, 24, 2))
ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 2)], rotation=45)
ax.set_title("Ciclo diario de PM2,5 por hora (hora local de Chile)")
ax.set_xlabel("Hora del día")
ax.set_ylabel("PM2,5 (µg/m³)")
ax.legend(fontsize=8.5)
fig.tight_layout()
fig.savefig(os.path.join(OUT_DIR, "fig_6_6_perfil_horario.png"), dpi=300)
plt.close(fig)

# Gráfico 4: Matriz de correlaciones (Pearson)
labels = ["PM2,5", "PM10", "Temp.", "Humedad", "Presión"]
mat = corr_pearson.values
fig, ax = plt.subplots(figsize=(6.2, 5.2))
im = ax.imshow(mat, cmap="coolwarm", vmin=-1, vmax=1)
ax.set_xticks(range(len(labels)))
ax.set_yticks(range(len(labels)))
ax.set_xticklabels(labels)
ax.set_yticklabels(labels)
ax.grid(False)
for i in range(len(labels)):
    for j in range(len(labels)):
        val = mat[i, j]
        color = "white" if abs(val) > 0.55 else "black"
        ax.text(j, i, f"{val:.2f}", ha="center", va="center", color=color, fontweight="bold")
fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Correlación de Pearson (r)")
ax.set_title("Matriz de correlaciones (telemetria_iot6)")
fig.tight_layout()
fig.savefig(os.path.join(OUT_DIR, "fig_6_6_correlaciones.png"), dpi=300)
plt.close(fig)

print(f"\nListo: 4 gráficos guardados en la carpeta '{OUT_DIR}/'.")