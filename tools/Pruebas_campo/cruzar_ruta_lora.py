import os
import math
import xml.etree.ElementTree as ET
import pandas as pd
import matplotlib.pyplot as plt
import mysql.connector

# --- CONFIGURACIÓN ---
ARCHIVO_GPS = "tools/Pruebas_campo/ruta_vuelta.gpx"  # Cambia a .csv si exportaste CSV
SALIDA_CSV = "tools/Pruebas_campo/resultados_ruta_lora.csv"
SALIDA_PNG = "tools/Pruebas_campo/cobertura_lora_ruta.png"

from pathlib import Path
from dotenv import load_dotenv

# Carga el .env desde la raíz del proyecto (dos niveles arriba de tools/Pruebas_campo/)
ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"
cargado = load_dotenv(dotenv_path=ENV_PATH)

print(f".env encontrado en {ENV_PATH}: {cargado}")
print("DB_HOST:", os.getenv("DB_HOST"))
print("DB_USER_ADMIN:", os.getenv("DB_USER_ADMIN"))
print("ADMIN_PASSWORD cargada:", bool(os.getenv("GRAFANA_ADMIN_PASSWORD")))

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "user": os.getenv("DB_USER_ADMIN"),
    "password": os.getenv("GRAFANA_ADMIN_PASSWORD"),
    "port": int(os.getenv("DB_PORT")),
    "database": "telemetria_campo",
    "charset": "utf8mb4",
    "autocommit": True,
}

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def cargar_gps(ruta):
    ext = os.path.splitext(ruta)[1].lower()
    filas = []
    if ext == ".gpx":
        tree = ET.parse(ruta)
        root = tree.getroot()
        ns = {"gpx": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}
        pts = root.findall(".//gpx:trkpt", ns) if ns else root.findall(".//trkpt")
        for pt in pts:
            t_el = pt.find("gpx:time", ns) if ns else pt.find("time")
            if t_el is not None and t_el.text:
                filas.append({
                    "timestamp": t_el.text.strip(),
                    "lat": float(pt.attrib["lat"]),
                    "lon": float(pt.attrib["lon"]),
                })
        df = pd.DataFrame(filas)
    else:
        df_raw = pd.read_csv(ruta)
        df_raw.columns = [c.strip().lower() for c in df_raw.columns]
        col_t = "date time" if "date time" in df_raw.columns else "time"
        df = df_raw[["latitude", "longitude", col_t]].rename(
            columns={"latitude": "lat", "longitude": "lon", col_t: "timestamp"}
        )

    # Convertir UTC de GPS Logger a hora local de Chile (sin tz para cruzar con MariaDB)
    df["timestamp"] = (
        pd.to_datetime(df["timestamp"], utc=True)
        .dt.tz_convert("America/Santiago")
        .dt.tz_localize(None)
    )
    return df.sort_values("timestamp").reset_index(drop=True)

# 1. Cargar recorrido GPS y calcular distancia a casa (punto final de la vuelta)
df_gps = cargar_gps(ARCHIVO_GPS)
casa_lat, casa_lon = df_gps.iloc[-1]["lat"], df_gps.iloc[-1]["lon"]
df_gps["distancia_m"] = df_gps.apply(
    lambda r: haversine_m(casa_lat, casa_lon, r["lat"], r["lon"]), axis=1
)

t_inicio = df_gps["timestamp"].min() - pd.Timedelta(seconds=10)
t_fin = df_gps["timestamp"].max() + pd.Timedelta(seconds=10)

# 2. Consultar paquetes LoRa en ese rango horario
conn = mysql.connector.connect(**DB_CONFIG)
query = """
    SELECT id, timestamp, nodo_id, seq, rssi, recibidas, corruptas, perdidas, etiqueta
    FROM mediciones
    WHERE timestamp BETWEEN %s AND %s
    ORDER BY timestamp ASC
"""
df_lora = pd.read_sql(query, conn, params=(t_inicio.to_pydatetime(), t_fin.to_pydatetime()))
conn.close()

# Filtrar lecturas falsas de RSSI (-255 o -999) dejando solo dBm reales
df_lora["rssi_valido"] = df_lora["rssi"].where((df_lora["rssi"] > -150) & (df_lora["rssi"] < 0))

# 3. Cruzar cada paquete LoRa con la coordenada GPS más cercana (máx. 10 s de diferencia)
df_cruzado = pd.merge_asof(
    df_lora,
    df_gps[["timestamp", "lat", "lon", "distancia_m"]],
    on="timestamp",
    direction="nearest",
    tolerance=pd.Timedelta("10s"),
)
df_cruzado.to_csv(SALIDA_CSV, index=False)

print(f"Puntos GPS cargados: {len(df_gps)} ({t_inicio} a {t_fin})")
print(f"Paquetes LoRa cruzados: {df_cruzado['lat'].notna().sum()} de {len(df_lora)}")
print(f"Distancia máxima registrada: {df_cruzado['distancia_m'].max():.1f} m")
print(f"Archivo guardado en: {SALIDA_CSV}")

# 4. Graficar RSSI vs Distancia
validos = df_cruzado.dropna(subset=["distancia_m", "rssi_valido"])
plt.figure(figsize=(9, 4.8))
plt.scatter(validos["distancia_m"], validos["rssi_valido"], alpha=0.65, c="#1f77b4", label="Paquetes recibidos")
plt.xlabel("Distancia en línea recta al receptor (m)")
plt.ylabel("RSSI (dBm)")
plt.title("Cobertura LoRa en terreno — Ruta de regreso")
plt.grid(True, linestyle="--", alpha=0.4)
plt.legend()
plt.tight_layout()
plt.savefig(SALIDA_PNG, dpi=150)
print(f"Gráfico guardado en: {SALIDA_PNG}")