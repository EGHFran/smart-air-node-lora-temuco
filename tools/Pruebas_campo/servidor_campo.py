"""
servidor_campo.py - Recibe paquetes HTTP desde el ESP32 receptor por Wi-Fi,
persiste pruebas de alcance en telemetria_campo y telemetria ambiental/espectral
en telemetria_iot6.

Ejecutar desde la raiz del proyecto:
    uvicorn tools.Pruebas_campo.servidor_campo:app --host 0.0.0.0 --port 8001
"""

import csv
import io
import os
from datetime import datetime, timezone

import pymysql
from dotenv import find_dotenv, load_dotenv
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

load_dotenv(find_dotenv())

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "user": os.getenv("DB_USER_CAMPO", "campo_writer"),
    "password": os.getenv("DB_PASS_CAMPO", ""),
    "port": int(os.getenv("DB_PORT", 3307)),
    "database": os.getenv("DB_NAME_CAMPO", "telemetria_campo"),
    "charset": "utf8mb4",
    "autocommit": True,
}

app = FastAPI(title="Telemetria Campo y Operacion LoRa")
etiqueta_actual = "0m_inicio"


class PaqueteLoRa(BaseModel):
    nodo: str
    seq: int
    rssi: int | None = None
    rec: int
    cor: int
    perd: int


class PaqueteAire(BaseModel):
    nodo: str
    seq: int
    pm1_0: float | None = None
    pm2_5: float | None = None
    pm10: float | None = None
    temperatura: float | None = None
    presion: float | None = None
    humedad: float | None = None
    lux: float | None = None
    rssi: int | None = None
    rec: int = 0
    cor: int = 0
    perd: int = 0


class PaqueteEspectro(BaseModel):
    nodo: str
    seq: int
    f1_415nm: int | None = None
    f2_445nm: int | None = None
    f3_480nm: int | None = None
    f4_515nm: int | None = None
    f5_555nm: int | None = None
    f6_590nm: int | None = None
    f7_630nm: int | None = None
    f8_680nm: int | None = None
    clear_ch: int | None = None
    nir: int | None = None
    rssi: int | None = None


def get_conn():
    return pymysql.connect(**DB_CONFIG, cursorclass=pymysql.cursors.DictCursor)


def _get_conn_iot():
    return pymysql.connect(
        host=DB_CONFIG["host"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        port=DB_CONFIG["port"],
        database=os.getenv("DB_NAME", "telemetria_iot6"),
        charset="utf8mb4",
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )


def _limpiar_sentinela(v: float | int | None):
    if v is None or v == -999 or v == -999.0:
        return None
    return v


@app.post("/ingesta")
def ingesta(p: PaqueteLoRa):
    rssi_val = None if (p.rssi is None or p.rssi <= -200 or p.rssi >= 0) else p.rssi
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO mediciones
                    (timestamp, nodo_id, seq, rssi, recibidas, corruptas, perdidas, etiqueta)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (ahora, p.nodo, p.seq, rssi_val, p.rec, p.cor, p.perd, etiqueta_actual),
            )
    print(f"[{ahora}] {p.nodo} SEQ={p.seq} RSSI={rssi_val} tag={etiqueta_actual}")
    return {"ok": True, "etiqueta": etiqueta_actual}


@app.post("/ingesta-aire")
def ingesta_aire(p: PaqueteAire):
    ahora_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rssi_val = None if (p.rssi is None or p.rssi <= -200 or p.rssi >= 0) else p.rssi

    valores = {
        "timestamp": ahora_utc,
        "nodo_id": p.nodo,
        "seq": p.seq,
        "pm1_0": _limpiar_sentinela(p.pm1_0),
        "pm2_5": _limpiar_sentinela(p.pm2_5),
        "pm10": _limpiar_sentinela(p.pm10),
        "temperatura": _limpiar_sentinela(p.temperatura),
        "presion": _limpiar_sentinela(p.presion),
        "humedad": _limpiar_sentinela(p.humedad),
        "lux": _limpiar_sentinela(p.lux),
        "rssi": rssi_val,
        "recibidas": p.rec,
        "corruptas": p.cor,
        "perdidas": p.perd,
    }

    with _get_conn_iot() as conn:
        with conn.cursor() as cur:
            cur.execute("DESCRIBE lecturas_raw")
            cols_validas = {r["Field"] for r in cur.fetchall() if r["Field"] != "id"}
            datos = {k: v for k, v in valores.items() if k in cols_validas}
            cols_sql = ", ".join(datos.keys())
            placeholders = ", ".join(["%s"] * len(datos))
            cur.execute(
                f"INSERT INTO lecturas_raw ({cols_sql}) VALUES ({placeholders})",
                tuple(datos.values()),
            )

    print(f"[{ahora_utc} UTC] AIRE {p.nodo} SEQ={p.seq} PM2.5={valores['pm2_5']} RSSI={rssi_val}")
    return {"ok": True, "tabla": "lecturas_raw"}


@app.post("/ingesta-espectro")
def ingesta_espectro(p: PaqueteEspectro):
    ahora_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rssi_val = None if (p.rssi is None or p.rssi <= -200 or p.rssi >= 0) else p.rssi
    nodo_limpio = p.nodo[:-1] if len(p.nodo) > 1 and p.nodo.endswith("E") else p.nodo

    valores = {
        "timestamp": ahora_utc,
        "nodo_id": nodo_limpio,
        "seq": p.seq,
        "f1_415nm": _limpiar_sentinela(p.f1_415nm),
        "f2_445nm": _limpiar_sentinela(p.f2_445nm),
        "f3_480nm": _limpiar_sentinela(p.f3_480nm),
        "f4_515nm": _limpiar_sentinela(p.f4_515nm),
        "f5_555nm": _limpiar_sentinela(p.f5_555nm),
        "f6_590nm": _limpiar_sentinela(p.f6_590nm),
        "f7_630nm": _limpiar_sentinela(p.f7_630nm),
        "f8_680nm": _limpiar_sentinela(p.f8_680nm),
        "clear_ch": _limpiar_sentinela(p.clear_ch),
        "nir": _limpiar_sentinela(p.nir),
        "rssi": rssi_val,
    }

    with _get_conn_iot() as conn:
        with conn.cursor() as cur:
            cur.execute("DESCRIBE lecturas_espectro")
            cols_validas = {r["Field"] for r in cur.fetchall() if r["Field"] != "id"}
            datos = {k: v for k, v in valores.items() if k in cols_validas}
            cols_sql = ", ".join(datos.keys())
            placeholders = ", ".join(["%s"] * len(datos))
            cur.execute(
                f"INSERT INTO lecturas_espectro ({cols_sql}) VALUES ({placeholders})",
                tuple(datos.values()),
            )

    print(f"[{ahora_utc} UTC] ESPECTRO {nodo_limpio} SEQ={p.seq} CLEAR={valores['clear_ch']}")
    return {"ok": True, "tabla": "lecturas_espectro"}


@app.get("/api")
def api_estado():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT timestamp, seq, rssi, recibidas, corruptas, perdidas, etiqueta
                FROM mediciones
                ORDER BY id DESC
                LIMIT 15
                """
            )
            filas = cur.fetchall()

    if not filas:
        return {
            "seq": -1, "rssi": None, "rec": 0, "cor": 0, "perd": 0,
            "hace_s": -1, "tag": etiqueta_actual, "ultimos": [],
        }

    ult = filas[0]
    hace_s = max(0, int((datetime.now() - ult["timestamp"]).total_seconds()))
    return {
        "seq": ult["seq"],
        "rssi": ult["rssi"],
        "rec": ult["recibidas"],
        "cor": ult["corruptas"],
        "perd": ult["perdidas"],
        "hace_s": hace_s,
        "tag": etiqueta_actual,
        "ultimos": [
            {
                "hora": f["timestamp"].strftime("%H:%M:%S"),
                "tag": f["etiqueta"],
                "seq": f["seq"],
                "rssi": f["rssi"],
                "perd": f["perdidas"],
            }
            for f in filas
        ],
    }


@app.get("/tag")
def fijar_tag(v: str = ""):
    global etiqueta_actual
    limpio = v.replace(",", "_").replace('"', "").strip()[:60]
    if limpio:
        etiqueta_actual = limpio
    return {"tag": etiqueta_actual}


@app.get("/csv")
def descargar_csv():
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, timestamp, nodo_id, seq, rssi, recibidas, corruptas, perdidas, etiqueta
                FROM mediciones
                ORDER BY id ASC
                """
            )
            filas = cur.fetchall()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "timestamp", "nodo_id", "seq", "rssi", "recibidas", "corruptas", "perdidas", "etiqueta"])
    for f in filas:
        w.writerow([
            f["id"], f["timestamp"].strftime("%Y-%m-%d %H:%M:%S"), f["nodo_id"],
            f["seq"], "" if f["rssi"] is None else f["rssi"],
            f["recibidas"], f["corruptas"], f["perdidas"], f["etiqueta"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=telemetria_campo.csv"},
    )


PAGINA_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Telemetria Campo LoRa</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 14px; }
  h2 { margin: 0 0 10px; font-size: 1.15rem; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
  .card { background: #1e293b; border-radius: 10px; padding: 12px; text-align: center; }
  .lbl { font-size: 0.78rem; color: #94a3b8; }
  .val { font-size: 1.55rem; font-weight: 700; margin-top: 4px; }
  .row { display: flex; gap: 8px; margin-bottom: 10px; }
  input { flex: 1; padding: 10px; border-radius: 8px; border: 1px solid #334155; background: #1e293b; color: #fff; font-size: 1rem; }
  button, a.btn { padding: 10px 14px; border-radius: 8px; border: none; font-weight: 600; cursor: pointer; text-decoration: none; color: #fff; font-size: 0.9rem; }
  .b-blue { background: #2563eb; }
  .b-green { background: #16a34a; }
  table { width: 100%; border-collapse: collapse; font-size: 0.82rem; background: #1e293b; border-radius: 8px; overflow: hidden; }
  th, td { padding: 7px 5px; border-bottom: 1px solid #334155; text-align: center; }
  th { background: #334155; }
</style>
</head>
<body>
  <h2>Telemetria Campo LoRa (Base en casa)</h2>
  <div class="grid">
    <div class="card"><div class="lbl">Ultimo SEQ</div><div class="val" id="seq">-</div></div>
    <div class="card"><div class="lbl">RSSI (dBm)</div><div class="val" id="rssi">-</div></div>
    <div class="card"><div class="lbl">Recibidas / Perdidas</div><div class="val" id="rp">0 / 0</div></div>
    <div class="card"><div class="lbl">PDR / Hace</div><div class="val" id="pdr">-</div></div>
  </div>
  <div class="row">
    <input id="tag" placeholder="Punto (ej. 200m_esquina)">
    <button class="b-blue" onclick="fijarTag()">Fijar</button>
  </div>
  <div class="row">
    <a class="btn b-green" href="/csv" style="flex:1;text-align:center;">Descargar CSV desde BD</a>
  </div>
  <div style="font-size:0.82rem;color:#94a3b8;margin-bottom:8px;">
    Punto activo: <b id="tagAct" style="color:#38bdf8;">0m_inicio</b> | Corruptas: <b id="cor">0</b>
  </div>
  <table>
    <thead><tr><th>Hora</th><th>Punto</th><th>SEQ</th><th>RSSI</th><th>Perd.</th></tr></thead>
    <tbody id="tb"></tbody>
  </table>
<script>
async function actualizar() {
  try {
    const r = await fetch('/api');
    const d = await r.json();
    document.getElementById('seq').textContent = d.seq >= 0 ? d.seq : '-';
    document.getElementById('rssi').textContent = d.rssi !== null ? d.rssi : 'NA';
    document.getElementById('rp').textContent = d.rec + ' / ' + d.perd;
    document.getElementById('cor').textContent = d.cor;
    document.getElementById('tagAct').textContent = d.tag;
    const tot = d.rec + d.perd;
    const pdr = tot > 0 ? ((d.rec * 100) / tot).toFixed(0) + '%' : '-';
    const hace = d.hace_s >= 0 ? d.hace_s + 's' : '-';
    document.getElementById('pdr').textContent = pdr + ' / ' + hace;
    document.getElementById('tb').innerHTML = d.ultimos.map(x =>
      `<tr><td>${x.hora}</td><td>${x.tag}</td><td>${x.seq}</td><td>${x.rssi === null ? 'NA' : x.rssi}</td><td>${x.perd}</td></tr>`
    ).join('');
  } catch (e) {}
}
async function fijarTag() {
  const v = document.getElementById('tag').value.trim();
  if (!v) return;
  await fetch('/tag?v=' + encodeURIComponent(v));
  actualizar();
}
actualizar();
setInterval(actualizar, 2000);
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def panel():
    return PAGINA_HTML