from pathlib import Path
import copy
import xml.etree.ElementTree as ET
import pandas as pd

ENTRADA = Path("tools/Pruebas_campo/20261128-205220.gpx")  # Ajusta al nombre real de tu GPX
CARPETA_SALIDA = ENTRADA.parent

tree = ET.parse(ENTRADA)
root = tree.getroot()

# Detecta el namespace real (GPX 1.0 o 1.1) para no romper la estructura
ns_uri = root.tag.split("}")[0].strip("{") if "}" in root.tag else ""
if ns_uri:
    ET.register_namespace("", ns_uri)
ns = {"gpx": ns_uri} if ns_uri else {}

trkpts = root.findall(".//gpx:trkpt", ns) if ns else root.findall(".//trkpt")

por_fecha = {}
for pt in trkpts:
    t_el = pt.find("gpx:time", ns) if ns else pt.find("time")
    if t_el is None or not t_el.text:
        continue
    fecha_cl = (
        pd.to_datetime(t_el.text.strip(), utc=True)
        .tz_convert("America/Santiago")
        .strftime("%Y-%m-%d")
    )
    por_fecha.setdefault(fecha_cl, []).append(pt)

for fecha, puntos in sorted(por_fecha.items()):
    nuevo_root = copy.deepcopy(root)
    segs = nuevo_root.findall(".//gpx:trkseg", ns) if ns else nuevo_root.findall(".//trkseg")
    # Vacía los segmentos y deja solo los puntos de esta fecha local
    for seg in segs:
        for hijo in list(seg):
            seg.remove(hijo)
    for pt in puntos:
        segs[0].append(copy.deepcopy(pt))

    salida = CARPETA_SALIDA / f"ruta_{fecha}.gpx"
    ET.ElementTree(nuevo_root).write(salida, encoding="utf-8", xml_declaration=True)
    print(f"Generado: {salida} ({len(puntos)} puntos)")