import copy
import io
import json
import math
import os
import shutil
import traceback
import uuid
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pymysql
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

API_DIR = Path(__file__).resolve().parent
STATIC_PRUEBAS_DIR = API_DIR / "static" / "pruebas"
STAGING_PRUEBAS_DIR = STATIC_PRUEBAS_DIR / "_staging"
STATIC_PRUEBAS_DIR.mkdir(parents=True, exist_ok=True)
STAGING_PRUEBAS_DIR.mkdir(parents=True, exist_ok=True)

ANCHO_TRAMO_M = 200


def _campo_db_config():
    if os.getenv("DB_USER_CAMPO"):
        user = os.getenv("DB_USER_CAMPO")
        password = os.getenv("DB_PASS_CAMPO", "")
    else:
        user = os.getenv("DB_USER")
        password = os.getenv("DB_PASS", "")

    return {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("DB_PORT", 3306)),
        "user": user,
        "password": password,
        "database": os.getenv("DB_NAME_CAMPO", "telemetria_campo"),
        "charset": "utf8mb4",
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": True,
    }


@contextmanager
def db_campo():
    conn = pymysql.connect(**_campo_db_config())
    try:
        yield conn.cursor()
    finally:
        conn.close()


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _parsear_gps_bytes(contenido: bytes, nombre_archivo: str) -> pd.DataFrame:
    ext = os.path.splitext(nombre_archivo)[1].lower()
    if ext == ".gpx":
        root = ET.fromstring(contenido)
        ns = {"gpx": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}
        pts = root.findall(".//gpx:trkpt", ns) if ns else root.findall(".//trkpt")
        filas = []
        for pt in pts:
            t_el = pt.find("gpx:time", ns) if ns else pt.find("time")
            if t_el is not None and t_el.text:
                filas.append(
                    {
                        "timestamp": t_el.text.strip(),
                        "lat": float(pt.attrib["lat"]),
                        "lon": float(pt.attrib["lon"]),
                    }
                )
        if not filas:
            raise HTTPException(
                status_code=400,
                detail="El archivo GPX no contiene puntos con marca de tiempo (<time>).",
            )
        df = pd.DataFrame(filas)
    elif ext == ".csv":
        df_raw = pd.read_csv(io.BytesIO(contenido))
        df_raw.columns = [c.strip().lower() for c in df_raw.columns]
        col_t = next((c for c in ["date time", "timestamp", "time"] if c in df_raw.columns), None)
        col_lat = next((c for c in ["latitude", "lat"] if c in df_raw.columns), None)
        col_lon = next((c for c in ["longitude", "lon", "lng"] if c in df_raw.columns), None)
        if not (col_t and col_lat and col_lon):
            raise HTTPException(
                status_code=400,
                detail="El CSV GPS debe incluir columnas de tiempo (date time/time), latitude y longitude.",
            )
        df = df_raw[[col_lat, col_lon, col_t]].rename(
            columns={col_lat: "lat", col_lon: "lon", col_t: "timestamp"}
        )
    else:
        raise HTTPException(status_code=400, detail="Formato GPS no soportado. Sube un .gpx o .csv.")

    df["timestamp"] = (
        pd.to_datetime(df["timestamp"], format="mixed", utc=True, errors="coerce")
        .dt.tz_convert("America/Santiago")
        .dt.tz_localize(None)
        .astype("datetime64[ns]")
    )
    df = df.dropna(subset=["timestamp", "lat", "lon"]).sort_values("timestamp").reset_index(drop=True)
    if df.empty:
        raise HTTPException(status_code=400, detail="No se pudieron interpretar fechas válidas en el archivo GPS.")
    return df


def _parsear_logs_nodo_bytes(contenido: bytes, nombre_archivo: str, nodo_id: str) -> pd.DataFrame:
    ext = os.path.splitext(nombre_archivo)[1].lower()
    if ext == ".csv":
        df_raw = pd.read_csv(io.BytesIO(contenido))
    elif ext == ".json":
        data = json.loads(contenido.decode("utf-8"))
        df_raw = pd.DataFrame(data if isinstance(data, list) else data.get("mediciones", []))
    else:
        raise HTTPException(
            status_code=400,
            detail="El archivo de logs del nodo debe ser .csv o .json (columnas: timestamp, seq, rssi).",
        )

    df_raw.columns = [c.strip().lower() for c in df_raw.columns]
    col_t = next((c for c in ["timestamp", "time", "fecha_hora", "date time"] if c in df_raw.columns), None)
    col_seq = next((c for c in ["seq", "secuencia", "packet_id", "id"] if c in df_raw.columns), None)
    col_rssi = next((c for c in ["rssi", "rssi_dbm"] if c in df_raw.columns), None)

    if not (col_t and col_seq and col_rssi):
        raise HTTPException(
            status_code=400,
            detail="El archivo del nodo debe incluir columnas: timestamp, seq y rssi.",
        )

    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(df_raw[col_t], format="mixed", errors="coerce").astype("datetime64[ns]"),
            "nodo_id": nodo_id,
            "seq": pd.to_numeric(df_raw[col_seq], errors="coerce"),
            "rssi": pd.to_numeric(df_raw[col_rssi], errors="coerce"),
        }
    ).dropna(subset=["timestamp", "seq"])

    if df.empty:
        raise HTTPException(status_code=400, detail="El archivo de logs del nodo no contiene filas válidas.")

    df["seq"] = df["seq"].astype(int)
    df["rssi"] = df["rssi"].fillna(-120).astype(int)
    return df.sort_values("seq").reset_index(drop=True)


def _dividir_gpx_por_fecha(contenido: bytes) -> dict[str, bytes]:
    root = ET.fromstring(contenido)
    ns_uri = root.tag.split("}")[0].strip("{") if "}" in root.tag else ""
    ns = {"gpx": ns_uri} if ns_uri else {}
    trkpts = root.findall(".//gpx:trkpt", ns) if ns else root.findall(".//trkpt")

    if not trkpts:
        raise HTTPException(status_code=400, detail="El archivo GPX no contiene puntos (<trkpt>).")

    por_fecha: dict[str, list] = {}
    for pt in trkpts:
        t_el = pt.find("gpx:time", ns) if ns else pt.find("time")
        if t_el is None or not t_el.text:
            continue
        dt = pd.to_datetime(t_el.text.strip(), format="ISO8601", utc=True, errors="coerce")
        if pd.isna(dt):
            continue
        fecha_cl = dt.tz_convert("America/Santiago").strftime("%Y-%m-%d")
        por_fecha.setdefault(fecha_cl, []).append(pt)

    if not por_fecha:
        raise HTTPException(status_code=400, detail="El archivo GPX no contiene marcas de tiempo válidas (<time>).")

    if ns_uri:
        ET.register_namespace("", ns_uri)

    archivos: dict[str, bytes] = {}
    for fecha, puntos in sorted(por_fecha.items()):
        nuevo_root = copy.deepcopy(root)
        segs = nuevo_root.findall(".//gpx:trkseg", ns) if ns else nuevo_root.findall(".//trkseg")
        if not segs:
            raise HTTPException(status_code=400, detail="Estructura GPX inválida: falta <trkseg>.")
        for seg in segs:
            for hijo in list(seg):
                seg.remove(hijo)
        for pt in puntos:
            segs[0].append(copy.deepcopy(pt))
        archivos[f"ruta_{fecha}.gpx"] = ET.tostring(
            nuevo_root, encoding="utf-8", xml_declaration=True
        )
    return archivos


def _dividir_csv_por_fecha(contenido: bytes) -> dict[str, bytes]:
    df = pd.read_csv(io.BytesIO(contenido))
    mapa_cols = {c.strip().lower(): c for c in df.columns}
    col_t_key = next((k for k in ["date time", "timestamp", "time"] if k in mapa_cols), None)
    if not col_t_key:
        raise HTTPException(
            status_code=400,
            detail="El CSV debe incluir una columna de tiempo ('date time', 'timestamp' o 'time').",
        )

    col_t = mapa_cols[col_t_key]
    fechas_cl = (
        pd.to_datetime(df[col_t], format="mixed", utc=True, errors="coerce")
        .dt.tz_convert("America/Santiago")
        .dt.strftime("%Y-%m-%d")
    )
    if fechas_cl.isna().all():
        raise HTTPException(status_code=400, detail="No se pudieron interpretar fechas válidas en el CSV.")

    archivos: dict[str, bytes] = {}
    for fecha, indices in df.groupby(fechas_cl).groups.items():
        sub = df.loc[indices]
        archivos[f"ruta_{fecha}.csv"] = sub.to_csv(index=False).encode("utf-8")
    return archivos


def _cruzar_gps_y_lora(
    gps_bytes: bytes,
    gps_filename: str,
    nodo_id: str,
    receptor_lat: float,
    receptor_lon: float,
    nodo_bytes: Optional[bytes] = None,
    nodo_filename: Optional[str] = None,
) -> dict:
    df_gps = _parsear_gps_bytes(gps_bytes, gps_filename)
    fecha_ruta = df_gps["timestamp"].iloc[0].date()
    t_inicio = (df_gps["timestamp"].min() - pd.Timedelta(seconds=10)).to_pydatetime()
    t_fin = (df_gps["timestamp"].max() + pd.Timedelta(seconds=10)).to_pydatetime()

    if nodo_bytes and nodo_filename:
        df_lora = _parsear_logs_nodo_bytes(nodo_bytes, nodo_filename, nodo_id)
        df_lora = df_lora[
            (df_lora["timestamp"] >= pd.Timestamp(t_inicio))
            & (df_lora["timestamp"] <= pd.Timestamp(t_fin))
        ].reset_index(drop=True)
        fuente_lora = f"Archivo adjunto ({nodo_filename})"
    else:
        with db_campo() as cur:
            cur.execute(
                """
                SELECT id, timestamp, nodo_id, seq, rssi
                FROM mediciones
                WHERE nodo_id = %s AND timestamp BETWEEN %s AND %s
                ORDER BY seq ASC, timestamp ASC
                """,
                (nodo_id, t_inicio, t_fin),
            )
            meds = cur.fetchall()
        if not meds:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"No se encontraron paquetes para el nodo '{nodo_id}' en telemetria_campo.mediciones "
                    f"entre {t_inicio.strftime('%Y-%m-%d %H:%M:%S')} y {t_fin.strftime('%Y-%m-%d %H:%M:%S')}. "
                    f"Si usaste otro gateway local, adjunta el CSV/JSON de logs del nodo."
                ),
            )
        df_lora = pd.DataFrame(meds)
        df_lora["timestamp"] = pd.to_datetime(df_lora["timestamp"]).astype("datetime64[ns]")
        fuente_lora = "Base de datos en vivo (telemetria_campo.mediciones)"

    if df_lora.empty:
        raise HTTPException(
            status_code=400,
            detail="No hay paquetes LoRa dentro de la ventana horaria del archivo GPS.",
        )

    df_lora = df_lora.sort_values("seq").reset_index(drop=True)
    df_lora["lost_before"] = (df_lora["seq"].diff().fillna(1) - 1).clip(lower=0).astype(int)
    df_lora["rssi_valido"] = df_lora["rssi"].where((df_lora["rssi"] > -150) & (df_lora["rssi"] < 0))

    df_lora_ts = df_lora.sort_values("timestamp").reset_index(drop=True)
    df_cruzado = pd.merge_asof(
        df_lora_ts,
        df_gps[["timestamp", "lat", "lon"]],
        on="timestamp",
        direction="nearest",
        tolerance=pd.Timedelta("10s"),
    )

    if df_cruzado["lat"].notna().sum() == 0:
        raise HTTPException(
            status_code=400,
            detail="Los timestamps del GPS y los del nodo no coincidieron (tolerancia ±10 s).",
        )

    df_cruzado["distancia_m"] = df_cruzado.apply(
        lambda r: _haversine_m(receptor_lat, receptor_lon, r["lat"], r["lon"])
        if pd.notna(r["lat"]) and pd.notna(r["lon"])
        else np.nan,
        axis=1,
    )

    df_validos = df_cruzado.dropna(subset=["lat", "lon", "distancia_m"]).copy()
    seq_esperados = int(df_lora["seq"].max() - df_lora["seq"].min() + 1)
    total_rec = int(df_lora["seq"].nunique())
    total_perd = max(0, seq_esperados - total_rec)
    pdr_pct = round(total_rec / seq_esperados * 100.0, 2) if seq_esperados > 0 else 0.0
    dist_max = round(float(df_validos["distancia_m"].max()), 2)
    dist_min = round(float(df_validos["distancia_m"].min()), 2)
    rssi_prom = (
        round(float(df_lora["rssi_valido"].mean()), 2)
        if df_lora["rssi_valido"].notna().any()
        else None
    )
    rssi_min = (
        int(df_lora["rssi_valido"].min()) if df_lora["rssi_valido"].notna().any() else None
    )

    puntos_lista = [
        {
            "t": row.timestamp.strftime("%H:%M:%S"),
            "seq": int(row.seq),
            "rssi": int(row.rssi_valido) if pd.notna(row.rssi_valido) else None,
            "lost_before": int(row.lost_before),
            "lat": float(row.lat),
            "lon": float(row.lon),
            "distancia_m": round(float(row.distancia_m), 2),
        }
        for row in df_validos.itertuples()
    ]

    return {
        "df_cruzado": df_cruzado,
        "df_validos": df_validos,
        "fecha_ruta": fecha_ruta,
        "inicio_ts": df_cruzado["timestamp"].min().to_pydatetime(),
        "fin_ts": df_cruzado["timestamp"].max().to_pydatetime(),
        "total_paquetes": total_rec,
        "paquetes_con_gps": len(df_validos),
        "paquetes_perdidos": total_perd,
        "pdr_pct": pdr_pct,
        "distancia_min_m": dist_min,
        "distancia_max_m": dist_max,
        "rssi_prom": rssi_prom,
        "rssi_min": rssi_min,
        "fuente_lora": fuente_lora,
        "puntos": puntos_lista,
    }


def _auditar_ruta_con_ia(resumen_tecnico: dict) -> dict:
    """Evalúa la calidad técnica del cruce y redacta el dictamen del ticket usando Gemini (con fallback por reglas)."""
    hallazgos_reglas = []
    nivel_reglas = "APROBADO"

    pts_gps = resumen_tecnico["paquetes_con_gps"]
    tot_paq = resumen_tecnico["total_paquetes"]
    ratio_cruce = (pts_gps / tot_paq * 100.0) if tot_paq > 0 else 0.0
    dist_max = resumen_tecnico["distancia_max_m"]
    dist_min = resumen_tecnico["distancia_min_m"]
    pdr = resumen_tecnico["pdr_pct"]

    if pts_gps < 5:
        nivel_reglas = "RECHAZADO"
        hallazgos_reglas.append(f"Muy pocos puntos georreferenciados ({pts_gps}); se requieren al menos 5.")
    if dist_max > 25000:
        nivel_reglas = "RECHAZADO"
        hallazgos_reglas.append(
            f"Distancia máxima anómala ({dist_max:.0f} m). Verifica las coordenadas del nodo receptor."
        )
    elif dist_min > 3000:
        if nivel_reglas == "APROBADO":
            nivel_reglas = "OBSERVACIONES"
        hallazgos_reglas.append(
            f"El punto más cercano de la ruta está a {dist_min:.0f} m del receptor declarado; confirma lat/lon del nodo."
        )

    if ratio_cruce < 60.0 and nivel_reglas != "RECHAZADO":
        if nivel_reglas == "APROBADO":
            nivel_reglas = "OBSERVACIONES"
        hallazgos_reglas.append(
            f"Solo el {ratio_cruce:.1f}% de los paquetes LoRa coincidieron en tiempo con el GPS."
        )

    if pdr < 50.0 and nivel_reglas != "RECHAZADO":
        if nivel_reglas == "APROBADO":
            nivel_reglas = "OBSERVACIONES"
        hallazgos_reglas.append(f"PDR bajo ({pdr:.1f}%), alta pérdida de paquetes durante la prueba.")

    if not hallazgos_reglas:
        hallazgos_reglas.append("Sincronización GPS–LoRa consistente, coordenadas dentro de rango urbano y señal válida.")

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key and nivel_reglas != "RECHAZADO":
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                "Eres un auditor técnico de telemetría ambiental LoRa (915 MHz). "
                "Revisa el siguiente resumen de una ruta de prueba de campo que un investigador solicita integrar "
                "al sistema oficial y genera un dictamen breve y profesional en español.\n\n"
                f"Datos de la solicitud:\n{json.dumps(resumen_tecnico, ensure_ascii=False, indent=2)}\n\n"
                f"Pre-chequeo automático: estado={nivel_reglas}, hallazgos={hallazgos_reglas}.\n"
                "Responde estrictamente en JSON con las claves:\n"
                '- "estado_ia": "APROBADO", "OBSERVACIONES" o "RECHAZADO"\n'
                '- "resumen": diagnóstico técnico en 2 oraciones máximo\n'
                '- "hallazgos": lista de 2 a 4 puntos concretos sobre calidad de datos, nodo y señal\n'
                '- "recomendacion": acción sugerida para el investigador o administrador'
            )
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            parsed = json.loads(resp.text)
            estado_ia = str(parsed.get("estado_ia", nivel_reglas)).upper()
            if estado_ia not in {"APROBADO", "OBSERVACIONES", "RECHAZADO"}:
                estado_ia = nivel_reglas
            return {
                "estado_ia": estado_ia,
                "resumen": parsed.get("resumen", hallazgos_reglas[0]),
                "hallazgos": parsed.get("hallazgos", hallazgos_reglas),
                "recomendacion": parsed.get(
                    "recomendacion",
                    "Confirmar la integración al mapa oficial."
                    if estado_ia == "APROBADO"
                    else "Revisar observaciones con el administrador antes de publicar.",
                ),
                "motor": "Gemini 2.5 Flash",
            }
        except Exception:
            pass

    return {
        "estado_ia": nivel_reglas,
        "resumen": (
            f"Auditoría técnica completada para nodo {resumen_tecnico['nodo_id']} "
            f"({pts_gps} puntos georreferenciados, PDR {pdr:.1f}%, alcance máx. {dist_max:.0f} m)."
        ),
        "hallazgos": hallazgos_reglas,
        "recomendacion": (
            "Datos consistentes. Puedes confirmar la publicación de la ruta."
            if nivel_reglas == "APROBADO"
            else "Ticket marcado con observaciones para revisión del administrador."
            if nivel_reglas == "OBSERVACIONES"
            else "Corrige las coordenadas del nodo o el archivo GPS y vuelve a previsualizar."
        ),
        "motor": "Auditoría Técnica Automática",
    }


def _generar_graficos_ruta(df_cruzado: pd.DataFrame, out_dir: Path, titulo_ruta: str) -> list[tuple[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    generadas = []

    df_gps = df_cruzado.dropna(subset=["lat", "lon", "distancia_m"]).copy()
    if df_gps.empty:
        return generadas

    max_dist = int(np.ceil(max(ANCHO_TRAMO_M, df_gps["distancia_m"].max()) / ANCHO_TRAMO_M) * ANCHO_TRAMO_M)
    bins = list(range(0, max_dist + ANCHO_TRAMO_M, ANCHO_TRAMO_M))
    labels = [f"{bins[i]}–{bins[i + 1]}" for i in range(len(bins) - 1)]
    df_gps["tramo"] = pd.cut(df_gps["distancia_m"], bins=bins, labels=labels, right=True, include_lowest=True)

    resumen = []
    for lbl in labels:
        sub = df_gps[df_gps["tramo"] == lbl]
        if sub.empty:
            continue
        rec = len(sub)
        lost = int(sub["lost_before"].sum())
        exp = rec + lost
        pdr = (rec / exp * 100.0) if exp > 0 else 0.0
        resumen.append({"tramo": lbl, "rec": rec, "exp": exp, "pdr": pdr})
    df_bins = pd.DataFrame(resumen)

    # 1. RSSI vs Distancia
    val = df_gps.dropna(subset=["rssi_valido"])
    if not val.empty:
        fig, ax = plt.subplots(figsize=(9, 4.8), dpi=140)
        sc = ax.scatter(
            val["distancia_m"],
            val["rssi_valido"],
            c=val["rssi_valido"],
            cmap="RdYlGn",
            vmin=-110,
            vmax=-30,
            s=24,
            alpha=0.85,
            label="Paquetes recibidos",
        )
        val_fit = val[val["distancia_m"] >= 20]
        if len(val_fit) >= 5 and val_fit["distancia_m"].nunique() > 2:
            slope, intercept = np.polyfit(np.log10(val_fit["distancia_m"]), val_fit["rssi_valido"], 1)
            d_grid = np.linspace(20, val["distancia_m"].max(), 200)
            ax.plot(
                d_grid,
                intercept + slope * np.log10(d_grid),
                color="#1b3b6f",
                lw=2,
                ls="--",
                label=f"Ajuste log (n ≈ {-slope / 10:.2f})",
            )
        piso = int(val["rssi_valido"].min())
        ax.axhline(piso, color="#c0392b", lw=1.2, ls=":", label=f"Piso observado ({piso} dBm)")
        plt.colorbar(sc, ax=ax, pad=0.02).set_label("RSSI (dBm)")
        ax.set_title(f"RSSI vs. Distancia — {titulo_ruta}", fontweight="bold")
        ax.set_xlabel("Distancia al receptor (m)")
        ax.set_ylabel("RSSI (dBm)")
        ax.grid(True, ls="--", alpha=0.35)
        ax.legend(loc="upper right", fontsize=8.5)
        fig.tight_layout()
        f1 = "01_rssi_vs_distancia.png"
        fig.savefig(out_dir / f1, dpi=140)
        plt.close(fig)
        generadas.append(("RSSI vs. Distancia al receptor", f1))

    # 2. PDR por tramo
    if not df_bins.empty:
        colores = [
            "#2e8b57" if p >= 95 else "#e69f00" if p >= 85 else "#d9534f"
            for p in df_bins["pdr"]
        ]
        fig, ax = plt.subplots(figsize=(9, 4.8), dpi=140)
        bars = ax.bar(df_bins["tramo"], df_bins["pdr"], color=colores, edgecolor="#333", lw=0.7, alpha=0.9)
        for bar, row in zip(bars, df_bins.itertuples()):
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                row.pdr + 1.5,
                f"{row.pdr:.1f}%\n({row.rec}/{row.exp})",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
            )
        ax.set_title(f"Tasa de Entrega de Paquetes (PDR) — {titulo_ruta}", fontweight="bold")
        ax.set_xlabel("Tramo de distancia (m)")
        ax.set_ylabel("PDR (%)")
        ax.set_ylim(0, 118)
        ax.tick_params(axis="x", rotation=20)
        ax.grid(True, axis="y", ls="--", alpha=0.35)
        fig.tight_layout()
        f2 = "02_pdr_por_tramo.png"
        fig.savefig(out_dir / f2, dpi=140)
        plt.close(fig)
        generadas.append(("Tasa de Entrega (PDR) por tramo", f2))

        # 3. Boxplot de RSSI por tramo
        tramos_con_datos = [
            t for t in df_bins["tramo"] if not df_gps.loc[df_gps["tramo"] == t, "rssi_valido"].dropna().empty
        ]
        if tramos_con_datos:
            datos_box = [
                df_gps.loc[df_gps["tramo"] == t, "rssi_valido"].dropna().values for t in tramos_con_datos
            ]
            fig, ax = plt.subplots(figsize=(9, 4.8), dpi=140)
            bp = ax.boxplot(
                datos_box,
                patch_artist=True,
                medianprops=dict(color="#111", lw=1.5),
                flierprops=dict(marker="o", markersize=4, alpha=0.5),
            )
            for patch, color in zip(bp["boxes"], colores[: len(tramos_con_datos)]):
                patch.set_facecolor(color)
                patch.set_alpha(0.65)
            ax.set_xticks(range(1, len(tramos_con_datos) + 1))
            ax.set_xticklabels(tramos_con_datos, rotation=20)
            ax.set_title(f"Distribución de RSSI por tramo — {titulo_ruta}", fontweight="bold")
            ax.set_xlabel("Tramo de distancia (m)")
            ax.set_ylabel("RSSI (dBm)")
            ax.grid(True, axis="y", ls="--", alpha=0.35)
            fig.tight_layout()
            f3 = "03_boxplot_rssi_tramos.png"
            fig.savefig(out_dir / f3, dpi=140)
            plt.close(fig)
            generadas.append(("Distribución estadística de RSSI por tramo", f3))

    # 4. Evolución temporal
    df_t = df_cruzado.sort_values("timestamp").copy()
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10, 6.2), dpi=140, sharex=True, gridspec_kw={"height_ratios": [2.2, 1.0]}
    )
    l1 = ax1.plot(df_t["timestamp"], df_t["rssi_valido"], color="#1f77b4", lw=1.4, label="RSSI (dBm)")
    ax1.set_ylabel("RSSI (dBm)", color="#1f77b4")
    ax1.grid(True, ls="--", alpha=0.35)

    ax1_r = ax1.twinx()
    l2 = ax1_r.plot(
        df_t["timestamp"], df_t["distancia_m"], color="#d95f02", lw=1.4, ls="--", label="Distancia (m)"
    )
    ax1_r.set_ylabel("Distancia (m)", color="#d95f02")
    ax1.legend(l1 + l2, [l.get_label() for l in l1 + l2], loc="upper left", fontsize=8.5)
    ax1.set_title(f"Evolución temporal de señal y pérdidas — {titulo_ruta}", fontweight="bold")

    perdidas = df_t[df_t["lost_before"] > 0]
    if not perdidas.empty:
        ax2.bar(perdidas["timestamp"], perdidas["lost_before"], width=0.00018, color="#c0392b", label="Paquetes perdidos")
    ax2.set_ylabel("Perdidos")
    ax2.set_xlabel("Hora local")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax2.grid(True, axis="y", ls="--", alpha=0.35)
    fig.tight_layout()
    f4 = "04_evolucion_temporal.png"
    fig.savefig(out_dir / f4, dpi=140)
    plt.close(fig)
    generadas.append(("Evolución temporal de señal y pérdidas", f4))

    return generadas


def _integrar_ticket_en_bd(ticket: dict, usuario_ejecutor: str) -> dict:
    staging_dir = STAGING_PRUEBAS_DIR / ticket["codigo_ticket"]
    gps_path = staging_dir / ticket["archivo_gps"]
    if not gps_path.exists():
        raise HTTPException(
            status_code=400,
            detail="Los archivos temporales del ticket expiraron. Genera una nueva previsualización.",
        )

    gps_bytes = gps_path.read_bytes()
    nodo_bytes = None
    if ticket.get("archivo_nodo"):
        nodo_path = staging_dir / ticket["archivo_nodo"]
        if nodo_path.exists():
            nodo_bytes = nodo_path.read_bytes()

    cruce = _cruzar_gps_y_lora(
        gps_bytes=gps_bytes,
        gps_filename=ticket["archivo_gps"],
        nodo_id=ticket["nodo_id"],
        receptor_lat=float(ticket["receptor_lat"]),
        receptor_lon=float(ticket["receptor_lon"]),
        nodo_bytes=nodo_bytes,
        nodo_filename=ticket.get("archivo_nodo"),
    )

    with db_campo() as cur:
        cur.execute(
            """
            SELECT id FROM rutas_campo
            WHERE nodo_id = %s AND fecha = %s AND inicio_ts = %s AND fin_ts = %s
            LIMIT 1
            """,
            (ticket["nodo_id"], cruce["fecha_ruta"], cruce["inicio_ts"], cruce["fin_ts"]),
        )
        if cur.fetchone():
            cur.execute(
                "UPDATE tickets_rutas SET estado_ticket = 'RECHAZADO' WHERE id = %s",
                (ticket["id"],),
            )
            raise HTTPException(
                status_code=400,
                detail="Esta ruta ya fue publicada anteriormente para ese nodo y horario.",
            )

        cur.execute(
            """
            INSERT INTO rutas_campo
            (fecha, nodo_id, nodo_nombre, nombre, notas, archivo_gps, inicio_ts, fin_ts,
             total_paquetes, paquetes_con_gps, paquetes_perdidos,
             pdr_pct, distancia_max_m, rssi_prom, casa_lat, casa_lon, creado_por)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                cruce["fecha_ruta"],
                ticket["nodo_id"],
                ticket["nodo_nombre"],
                ticket["nombre_ruta"],
                ticket["notas"],
                ticket["archivo_gps"],
                cruce["inicio_ts"],
                cruce["fin_ts"],
                cruce["total_paquetes"],
                cruce["paquetes_con_gps"],
                cruce["paquetes_perdidos"],
                cruce["pdr_pct"],
                cruce["distancia_max_m"],
                cruce["rssi_prom"],
                float(ticket["receptor_lat"]),
                float(ticket["receptor_lon"]),
                ticket["username"],
            ),
        )
        ruta_id = cur.lastrowid

        filas_puntos = [
            (
                ruta_id,
                row.timestamp.to_pydatetime(),
                int(row.seq),
                int(row.rssi_valido) if pd.notna(row.rssi_valido) else None,
                int(row.lost_before),
                float(row.lat),
                float(row.lon),
                round(float(row.distancia_m), 2),
            )
            for row in cruce["df_validos"].itertuples()
        ]
        cur.executemany(
            """
            INSERT INTO rutas_puntos
            (ruta_id, timestamp, seq, rssi, lost_before, lat, lon, distancia_m)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            filas_puntos,
        )

        dir_ruta = STATIC_PRUEBAS_DIR / str(ruta_id)
        graficos = _generar_graficos_ruta(cruce["df_cruzado"], dir_ruta, ticket["nombre_ruta"])
        for titulo_img, nombre_png in graficos:
            cur.execute(
                """
                INSERT INTO rutas_imagenes (ruta_id, fecha, titulo, ruta_archivo, tipo)
                VALUES (%s, %s, %s, %s, 'grafico')
                """,
                (ruta_id, cruce["fecha_ruta"], titulo_img, f"{ruta_id}/{nombre_png}"),
            )

        # Mover fotos adjuntadas en staging si existen
        for f_staging in staging_dir.glob("foto_*"):
            destino = dir_ruta / f_staging.name
            shutil.move(str(f_staging), str(destino))
            cur.execute(
                """
                INSERT INTO rutas_imagenes (ruta_id, fecha, titulo, ruta_archivo, tipo)
                VALUES (%s, %s, %s, %s, 'foto')
                """,
                (ruta_id, cruce["fecha_ruta"], f_staging.stem, f"{ruta_id}/{f_staging.name}"),
            )

        cur.execute(
            """
            UPDATE tickets_rutas
            SET estado_ticket = 'INTEGRADO', ruta_id_generada = %s
            WHERE id = %s
            """,
            (ruta_id, ticket["id"]),
        )

    shutil.rmtree(staging_dir, ignore_errors=True)
    return {
        "ok": True,
        "ruta_id": ruta_id,
        "fecha": str(cruce["fecha_ruta"]),
        "nombre": ticket["nombre_ruta"],
        "codigo_ticket": ticket["codigo_ticket"],
    }


def crear_router_pruebas(
    requiere_autenticado,
    requiere_subida,
    requiere_admin,
    verificar_token_fn,
) -> APIRouter:
    router = APIRouter(prefix="/api/admin/pruebas")

    # ---------- Lectura (admin, investigador y evaluador) ----------
    @router.get("/fechas")
    def listar_fechas(usuario=Depends(requiere_autenticado)):
        try:
            with db_campo() as cur:
                cur.execute(
                    """
                    SELECT fecha,
                           COUNT(*) AS total_rutas,
                           SUM(paquetes_con_gps) AS total_puntos,
                           ROUND(AVG(pdr_pct), 1) AS pdr_prom,
                           ROUND(MAX(distancia_max_m), 1) AS distancia_max_m
                    FROM rutas_campo
                    GROUP BY fecha
                    ORDER BY fecha DESC
                    """
                )
                filas = cur.fetchall()
            return [
                {
                    "fecha": str(f["fecha"]),
                    "total_rutas": int(f["total_rutas"]),
                    "total_puntos": int(f["total_puntos"] or 0),
                    "pdr_prom": float(f["pdr_prom"]) if f["pdr_prom"] is not None else None,
                    "distancia_max_m": float(f["distancia_max_m"]) if f["distancia_max_m"] is not None else None,
                }
                for f in filas
            ]
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.get("/por-fecha")
    def obtener_por_fecha(
        fecha: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
        usuario=Depends(requiere_autenticado),
    ):
        try:
            with db_campo() as cur:
                cur.execute(
                    """
                    SELECT id, fecha, nodo_id, nodo_nombre, nombre, notas, archivo_gps,
                           inicio_ts, fin_ts, total_paquetes, paquetes_con_gps, paquetes_perdidos,
                           pdr_pct, distancia_max_m, rssi_prom, casa_lat, casa_lon, creado_por
                    FROM rutas_campo
                    WHERE fecha = %s
                    ORDER BY inicio_ts ASC, id ASC
                    """,
                    (fecha,),
                )
                rutas_raw = cur.fetchall()

                if not rutas_raw:
                    return {"fecha": fecha, "rutas": [], "imagenes": []}

                rutas_salida = []
                for r in rutas_raw:
                    cur.execute(
                        """
                        SELECT timestamp, seq, rssi, lost_before, lat, lon, distancia_m
                        FROM rutas_puntos
                        WHERE ruta_id = %s
                        ORDER BY timestamp ASC, seq ASC
                        """,
                        (r["id"],),
                    )
                    pts = cur.fetchall()
                    rutas_salida.append(
                        {
                            "id": r["id"],
                            "fecha": str(r["fecha"]),
                            "nodo_id": r.get("nodo_id") or "N01",
                            "nodo_nombre": r.get("nodo_nombre") or "Receptor Base",
                            "creado_por": r.get("creado_por") or "",
                            "nombre": r["nombre"],
                            "notas": r["notas"],
                            "archivo_gps": r["archivo_gps"],
                            "inicio_ts": r["inicio_ts"].strftime("%Y-%m-%d %H:%M:%S") if r["inicio_ts"] else None,
                            "fin_ts": r["fin_ts"].strftime("%Y-%m-%d %H:%M:%S") if r["fin_ts"] else None,
                            "total_paquetes": int(r["total_paquetes"] or 0),
                            "paquetes_con_gps": int(r["paquetes_con_gps"] or 0),
                            "paquetes_perdidos": int(r["paquetes_perdidos"] or 0),
                            "pdr_pct": float(r["pdr_pct"]) if r["pdr_pct"] is not None else None,
                            "distancia_max_m": float(r["distancia_max_m"]) if r["distancia_max_m"] is not None else None,
                            "rssi_prom": float(r["rssi_prom"]) if r["rssi_prom"] is not None else None,
                            "casa_lat": float(r["casa_lat"]) if r["casa_lat"] is not None else None,
                            "casa_lon": float(r["casa_lon"]) if r["casa_lon"] is not None else None,
                            "puntos": [
                                {
                                    "t": p["timestamp"].strftime("%H:%M:%S"),
                                    "seq": int(p["seq"]),
                                    "rssi": int(p["rssi"]) if p["rssi"] is not None else None,
                                    "lost_before": int(p["lost_before"] or 0),
                                    "lat": float(p["lat"]),
                                    "lon": float(p["lon"]),
                                    "distancia_m": float(p["distancia_m"]),
                                }
                                for p in pts
                            ],
                        }
                    )

                cur.execute(
                    """
                    SELECT id, ruta_id, titulo, ruta_archivo, tipo
                    FROM rutas_imagenes
                    WHERE fecha = %s
                    ORDER BY tipo ASC, id ASC
                    """,
                    (fecha,),
                )
                imgs = cur.fetchall()

            imagenes_salida = [
                {
                    "id": im["id"],
                    "ruta_id": im["ruta_id"],
                    "titulo": im["titulo"],
                    "tipo": im["tipo"],
                    "url": f"/api/admin/pruebas/archivo/{im['ruta_archivo']}",
                }
                for im in imgs
            ]
            return {"fecha": fecha, "rutas": rutas_salida, "imagenes": imagenes_salida}
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.get("/archivo/{ruta_id}/{nombre_archivo}")
    def obtener_archivo_protegido(
        ruta_id: int,
        nombre_archivo: str,
        token: Optional[str] = Query(None),
    ):
        # Valida token firmado enviado por query string en etiquetas <img>
        if not token or verificar_token_fn(token) is None:
            raise HTTPException(status_code=401, detail="No autorizado para ver este recurso")

        base_dir = (STATIC_PRUEBAS_DIR / str(ruta_id)).resolve()
        archivo = (base_dir / nombre_archivo).resolve()
        if not str(archivo).startswith(str(base_dir)) or not archivo.is_file():
            raise HTTPException(status_code=404, detail="Archivo no encontrado")
        return FileResponse(archivo)

    # ---------- Tickets y previsualización (admin e investigador) ----------
    @router.get("/tickets")
    def listar_tickets(usuario=Depends(requiere_autenticado)):
        try:
            with db_campo() as cur:
                if usuario["r"] == "admin":
                    cur.execute(
                        """
                        SELECT id, codigo_ticket, username, nodo_id, nodo_nombre,
                               receptor_lat, receptor_lon, fecha_ruta, nombre_ruta, notas,
                               estado_ia, estado_ticket, diagnostico_ia, ruta_id_generada, creado_en
                        FROM tickets_rutas
                        WHERE estado_ticket = 'PENDIENTE' AND estado_ia = 'OBSERVACIONES'
                        ORDER BY creado_en DESC
                        LIMIT 30
                        """
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, codigo_ticket, username, nodo_id, nodo_nombre,
                               receptor_lat, receptor_lon, fecha_ruta, nombre_ruta, notas,
                               estado_ia, estado_ticket, diagnostico_ia, ruta_id_generada, creado_en
                        FROM tickets_rutas
                        WHERE username = %s AND estado_ticket = 'PENDIENTE' AND estado_ia = 'OBSERVACIONES'
                        ORDER BY creado_en DESC
                        LIMIT 20
                        """,
                        (usuario["u"],),
                    )
                filas = cur.fetchall()

            salida = []
            for f in filas:
                diag = json.loads(f["diagnostico_ia"]) if f["diagnostico_ia"] else {}
                salida.append(
                    {
                        "id": f["id"],
                        "codigo_ticket": f["codigo_ticket"],
                        "username": f["username"],
                        "nodo_id": f["nodo_id"],
                        "nodo_nombre": f["nodo_nombre"],
                        "receptor_lat": float(f["receptor_lat"]),
                        "receptor_lon": float(f["receptor_lon"]),
                        "fecha_ruta": str(f["fecha_ruta"]),
                        "nombre_ruta": f["nombre_ruta"],
                        "notas": f["notas"],
                        "estado_ia": f["estado_ia"],
                        "estado_ticket": f["estado_ticket"],
                        "diagnostico": diag,
                        "ruta_id_generada": f["ruta_id_generada"],
                        "creado_en": f["creado_en"].strftime("%Y-%m-%d %H:%M") if f["creado_en"] else None,
                    }
                )
            return salida
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/previsualizar-ticket")
    async def previsualizar_y_generar_ticket(
        archivo_gps: UploadFile = File(...),
        nodo_id: str = Form(...),
        nodo_nombre: str = Form(...),
        receptor_lat: float = Form(...),
        receptor_lon: float = Form(...),
        nombre_ruta: str = Form(""),
        notas: str = Form(""),
        archivo_nodo: Optional[UploadFile] = File(None),
        fotos: Optional[List[UploadFile]] = File(None),
        usuario=Depends(requiere_subida),
    ):
        try:
            nodo_id_clean = nodo_id.strip().upper()
            nodo_nombre_clean = nodo_nombre.strip()
            if not nodo_id_clean or not nodo_nombre_clean:
                raise HTTPException(status_code=400, detail="Debes indicar el ID y nombre del nodo receptor.")

            gps_bytes = await archivo_gps.read()
            if not gps_bytes:
                raise HTTPException(status_code=400, detail="El archivo GPS está vacío.")
            gps_filename = Path(archivo_gps.filename or "ruta.gpx").name

            nodo_bytes = None
            nodo_filename = None
            if archivo_nodo and archivo_nodo.filename:
                nodo_bytes = await archivo_nodo.read()
                if nodo_bytes:
                    nodo_filename = Path(archivo_nodo.filename).name

            cruce = _cruzar_gps_y_lora(
                gps_bytes=gps_bytes,
                gps_filename=gps_filename,
                nodo_id=nodo_id_clean,
                receptor_lat=receptor_lat,
                receptor_lon=receptor_lon,
                nodo_bytes=nodo_bytes,
                nodo_filename=nodo_filename,
            )

            titulo_final = (
                nombre_ruta.strip()
                or f"Ruta {cruce['fecha_ruta']} · {nodo_id_clean} ({cruce['inicio_ts'].strftime('%H:%M')})"
            )

            resumen_ia = {
                "usuario": usuario["u"],
                "rol": usuario["r"],
                "nodo_id": nodo_id_clean,
                "nodo_nombre": nodo_nombre_clean,
                "receptor_lat": receptor_lat,
                "receptor_lon": receptor_lon,
                "fecha_ruta": str(cruce["fecha_ruta"]),
                "nombre_ruta": titulo_final,
                "fuente_lora": cruce["fuente_lora"],
                "total_paquetes": cruce["total_paquetes"],
                "paquetes_con_gps": cruce["paquetes_con_gps"],
                "paquetes_perdidos": cruce["paquetes_perdidos"],
                "pdr_pct": cruce["pdr_pct"],
                "distancia_min_m": cruce["distancia_min_m"],
                "distancia_max_m": cruce["distancia_max_m"],
                "rssi_prom": cruce["rssi_prom"],
                "rssi_min": cruce["rssi_min"],
            }
            dictamen = _auditar_ruta_con_ia(resumen_ia)

            codigo_ticket = f"TKT-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
            dir_staging = STAGING_PRUEBAS_DIR / codigo_ticket
            dir_staging.mkdir(parents=True, exist_ok=True)
            (dir_staging / gps_filename).write_bytes(gps_bytes)
            if nodo_bytes and nodo_filename:
                (dir_staging / nodo_filename).write_bytes(nodo_bytes)

            if fotos:
                for foto in fotos:
                    if not foto.filename:
                        continue
                    ext = os.path.splitext(foto.filename)[1].lower() or ".jpg"
                    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
                        continue
                    fname = f"foto_{uuid.uuid4().hex[:8]}{ext}"
                    (dir_staging / fname).write_bytes(await foto.read())

            with db_campo() as cur:
                if dictamen["estado_ia"] == "APROBADO":
                    cur.execute(
                        """
                        SELECT id, codigo_ticket FROM tickets_rutas
                        WHERE username = %s AND estado_ticket = 'PENDIENTE' AND estado_ia = 'APROBADO'
                        """,
                        (usuario["u"],),
                    )
                    for previo in cur.fetchall():
                        shutil.rmtree(STAGING_PRUEBAS_DIR / previo["codigo_ticket"], ignore_errors=True)
                    cur.execute(
                        """
                        DELETE FROM tickets_rutas
                        WHERE username = %s AND estado_ticket = 'PENDIENTE' AND estado_ia = 'APROBADO'
                        """,
                        (usuario["u"],),
                    )

                cur.execute(
                    """
                    INSERT INTO tickets_rutas
                    (codigo_ticket, username, nodo_id, nodo_nombre, receptor_lat, receptor_lon,
                     fecha_ruta, nombre_ruta, notas, archivo_gps, archivo_nodo,
                     estado_ia, estado_ticket, diagnostico_ia, metricas_preview)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'PENDIENTE', %s, %s)
                    """,
                    (
                        codigo_ticket,
                        usuario["u"],
                        nodo_id_clean,
                        nodo_nombre_clean,
                        receptor_lat,
                        receptor_lon,
                        cruce["fecha_ruta"],
                        titulo_final,
                        notas.strip() or None,
                        gps_filename,
                        nodo_filename,
                        dictamen["estado_ia"],
                        json.dumps(dictamen, ensure_ascii=False),
                        json.dumps(resumen_ia, ensure_ascii=False),
                    ),
                )
                ticket_id = cur.lastrowid

            return {
                "ticket_id": ticket_id,
                "codigo_ticket": codigo_ticket,
                "estado_ia": dictamen["estado_ia"],
                "diagnostico": dictamen,
                "puede_confirmar_directo": dictamen["estado_ia"] == "APROBADO"
                or (dictamen["estado_ia"] == "OBSERVACIONES" and usuario["r"] == "admin"),
                "ruta_preview": {
                    "id": f"preview-{ticket_id}",
                    "fecha": str(cruce["fecha_ruta"]),
                    "nodo_id": nodo_id_clean,
                    "nodo_nombre": nodo_nombre_clean,
                    "nombre": f"[PREVISUALIZACIÓN] {titulo_final}",
                    "inicio_ts": cruce["inicio_ts"].strftime("%Y-%m-%d %H:%M:%S"),
                    "fin_ts": cruce["fin_ts"].strftime("%Y-%m-%d %H:%M:%S"),
                    "total_paquetes": cruce["total_paquetes"],
                    "paquetes_con_gps": cruce["paquetes_con_gps"],
                    "paquetes_perdidos": cruce["paquetes_perdidos"],
                    "pdr_pct": cruce["pdr_pct"],
                    "distancia_max_m": cruce["distancia_max_m"],
                    "rssi_prom": cruce["rssi_prom"],
                    "casa_lat": receptor_lat,
                    "casa_lon": receptor_lon,
                    "puntos": cruce["puntos"],
                },
            }
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/tickets/{ticket_id}/confirmar")
    def confirmar_ticket(ticket_id: int, usuario=Depends(requiere_subida)):
        try:
            with db_campo() as cur:
                cur.execute("SELECT * FROM tickets_rutas WHERE id = %s", (ticket_id,))
                ticket = cur.fetchone()

            if not ticket:
                raise HTTPException(status_code=404, detail="Ticket no encontrado")
            if ticket["estado_ticket"] != "PENDIENTE":
                raise HTTPException(status_code=400, detail=f"El ticket ya está en estado {ticket['estado_ticket']}.")
            if usuario["r"] != "admin" and ticket["username"] != usuario["u"]:
                raise HTTPException(status_code=403, detail="Solo puedes confirmar tus propios tickets.")
            if ticket["estado_ia"] == "RECHAZADO":
                raise HTTPException(
                    status_code=400,
                    detail="Este ticket fue rechazado por auditoría técnica. Corrige los datos y crea uno nuevo.",
                )
            if ticket["estado_ia"] == "OBSERVACIONES" and usuario["r"] != "admin":
                raise HTTPException(
                    status_code=403,
                    detail="Este ticket tiene observaciones y requiere aprobación de un administrador.",
                )

            return _integrar_ticket_en_bd(ticket, usuario["u"])
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/tickets/{ticket_id}/aprobar-admin")
    def aprobar_ticket_admin(ticket_id: int, usuario=Depends(requiere_admin)):
        try:
            with db_campo() as cur:
                cur.execute("SELECT * FROM tickets_rutas WHERE id = %s", (ticket_id,))
                ticket = cur.fetchone()

            if not ticket:
                raise HTTPException(status_code=404, detail="Ticket no encontrado")
            if ticket["estado_ticket"] != "PENDIENTE":
                raise HTTPException(status_code=400, detail=f"El ticket ya fue procesado ({ticket['estado_ticket']}).")

            return _integrar_ticket_en_bd(ticket, usuario["u"])
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/tickets/{ticket_id}/rechazar")
    def rechazar_ticket_admin(ticket_id: int, usuario=Depends(requiere_admin)):
        try:
            with db_campo() as cur:
                cur.execute("SELECT codigo_ticket FROM tickets_rutas WHERE id = %s", (ticket_id,))
                ticket = cur.fetchone()
                if not ticket:
                    raise HTTPException(status_code=404, detail="Ticket no encontrado")
                cur.execute("UPDATE tickets_rutas SET estado_ticket = 'RECHAZADO' WHERE id = %s", (ticket_id,))
            shutil.rmtree(STAGING_PRUEBAS_DIR / ticket["codigo_ticket"], ignore_errors=True)
            return {"ok": True}
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/dividir-gps")
    async def dividir_gps(
        archivo_gps: UploadFile = File(...),
        usuario=Depends(requiere_subida),
    ):
        try:
            contenido = await archivo_gps.read()
            if not contenido:
                raise HTTPException(status_code=400, detail="El archivo GPS está vacío.")

            nombre_orig = archivo_gps.filename or "ruta.gpx"
            ext = os.path.splitext(nombre_orig)[1].lower()
            base = Path(nombre_orig).stem

            if ext == ".gpx":
                archivos = _dividir_gpx_por_fecha(contenido)
            elif ext == ".csv":
                archivos = _dividir_csv_por_fecha(contenido)
            else:
                raise HTTPException(status_code=400, detail="Formato no soportado. Sube un archivo .gpx o .csv.")

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fname, data in archivos.items():
                    zf.writestr(fname, data)

            nombre_zip = f"{base}_por_fecha.zip"
            return Response(
                content=buf.getvalue(),
                media_type="application/zip",
                headers={"Content-Disposition": f'attachment; filename="{nombre_zip}"'},
            )
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.post("/{ruta_id}/imagenes")
    async def agregar_fotos_ruta(
        ruta_id: int,
        fotos: List[UploadFile] = File(...),
        usuario=Depends(requiere_subida),
    ):
        try:
            with db_campo() as cur:
                cur.execute("SELECT id, fecha, creado_por FROM rutas_campo WHERE id = %s", (ruta_id,))
                ruta = cur.fetchone()
                if not ruta:
                    raise HTTPException(status_code=404, detail="Ruta no encontrada")

                if usuario["r"] != "admin":
                    if not ruta.get("creado_por") or ruta["creado_por"] != usuario["u"]:
                        raise HTTPException(
                            status_code=403,
                            detail="Solo puedes agregar fotos a las rutas creadas por tu propia cuenta.",
                        )

                dir_ruta = STATIC_PRUEBAS_DIR / str(ruta_id)
                dir_ruta.mkdir(parents=True, exist_ok=True)
                agregadas = 0
                for foto in fotos:
                    if not foto.filename:
                        continue
                    ext = os.path.splitext(foto.filename)[1].lower() or ".jpg"
                    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
                        continue
                    fname = f"foto_{uuid.uuid4().hex[:8]}{ext}"
                    (dir_ruta / fname).write_bytes(await foto.read())
                    cur.execute(
                        """
                        INSERT INTO rutas_imagenes (ruta_id, fecha, titulo, ruta_archivo, tipo)
                        VALUES (%s, %s, %s, %s, 'foto')
                        """,
                        (ruta_id, ruta["fecha"], os.path.splitext(foto.filename)[0], f"{ruta_id}/{fname}"),
                    )
                    agregadas += 1

            return {"ok": True, "agregadas": agregadas}
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    @router.delete("/imagenes/{imagen_id}")
    def eliminar_foto_ruta(imagen_id: int, usuario=Depends(requiere_subida)):
        try:
            with db_campo() as cur:
                cur.execute(
                    """
                    SELECT i.id, i.ruta_id, i.ruta_archivo, i.tipo, r.creado_por
                    FROM rutas_imagenes i
                    JOIN rutas_campo r ON r.id = i.ruta_id
                    WHERE i.id = %s
                    """,
                    (imagen_id,),
                )
                img = cur.fetchone()
                if not img:
                    raise HTTPException(status_code=404, detail="Imagen no encontrada")
                if img["tipo"] != "foto":
                    raise HTTPException(
                        status_code=403,
                        detail="Los gráficos técnicos generados automáticamente no se pueden eliminar.",
                    )
                if usuario["r"] != "admin":
                    if not img.get("creado_por") or img["creado_por"] != usuario["u"]:
                        raise HTTPException(
                            status_code=403,
                            detail="Solo puedes eliminar fotos de las rutas creadas por tu propia cuenta.",
                        )
                cur.execute("DELETE FROM rutas_imagenes WHERE id = %s", (imagen_id,))

            archivo_path = (STATIC_PRUEBAS_DIR / img["ruta_archivo"]).resolve()
            if str(archivo_path).startswith(str(STATIC_PRUEBAS_DIR.resolve())) and archivo_path.is_file():
                archivo_path.unlink(missing_ok=True)

            return {"ok": True}
        except HTTPException:
            raise
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    # ---------- Eliminación de ruta completa (solo rol admin) ----------
    @router.delete("/{ruta_id}")
    def eliminar_ruta(ruta_id: int, usuario=Depends(requiere_admin)):
        try:
            with db_campo() as cur:
                cur.execute("DELETE FROM rutas_campo WHERE id = %s", (ruta_id,))
            dir_ruta = STATIC_PRUEBAS_DIR / str(ruta_id)
            if dir_ruta.exists():
                shutil.rmtree(dir_ruta, ignore_errors=True)
            return {"ok": True}
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")

    return router