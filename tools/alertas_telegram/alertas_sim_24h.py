"""Envía al canal de Telegram las alertas simuladas a 24 h ([CIU-SIM24H] e [INV-SIM24H]).

Prueba manual desde la raíz del proyecto:
    python -m tools.alertas_telegram.alertas_sim_24h --seed 42
"""
import argparse
import html
import sys
from pathlib import Path

import pandas as pd
import requests

from tools.alertas_telegram.config import CHANNEL_ID, TOKEN, TZ
from tools.alertas_telegram.graficos import grafico_reporte

# Permite importar predecir_sim_24h y comun_sim sin modificar sus imports internos
ML_SIM_DIR = Path(__file__).resolve().parent.parent / "ml_simulado"
if str(ML_SIM_DIR) not in sys.path:
    sys.path.insert(0, str(ML_SIM_DIR))

from comun_sim import CSV_DEFECTO, cargar_serie_horaria  # noqa: E402  # pyright: ignore[reportMissingImports]
from tools.ml_simulado.predecir_sim_24h import predecir_proximas_24h  # noqa: E402

ICONO_COLOR = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


def _esc(valor) -> str:
    return html.escape(str(valor), quote=False)


def formatear_ciudadano_sim24h(res: dict) -> str:
    cat = res["categoria"]
    icono = ICONO_COLOR.get(cat["color"], "🔵")
    return "\n".join([
        f"{icono} <b>[CIU-SIM24H] Aire Temuco — Pronóstico 24 h (Simulación)</b>",
        "",
        f"<b>Calidad esperada (próximas 24 h):</b> {_esc(cat['nombre'])}",
        f"<b>PM2.5 promedio proyectado:</b> {_esc(res['promedio_24h_predicho'])} µg/m³",
        f"<b>Hora de mayor concentración:</b> {_esc(res['hora_pico_local'])} (~{_esc(res['maximo_24h_predicho'])} µg/m³)",
        "",
        f"<b>🔥 Uso de estufa:</b> {_esc(cat['estufa'])}",
        f"<b>🫁 Salud:</b> {_esc(cat['salud'])}",
        "",
        f"🧪 Datos simulados (Estación Ñielol) · Base: {_esc(res['t_base_local'])}",
        "#Ciudadano #Simulacion",
    ])


def formatear_investigador_sim24h(res: dict) -> str:
    cat = res["categoria"]
    delta_prom = res["promedio_24h_predicho"] - res["pm2_5_actual"]
    delta_max = res["maximo_24h_predicho"] - res["pm2_5_actual"]
    return "\n".join([
        "🔬 <b>[INV-SIM24H] Reporte Técnico ML 24 h (Simulación)</b>",
        "",
        f"<b>Modelo:</b> <code>{_esc(res['modelo'])}</code> · <b>Seed:</b> <code>{_esc(res['seed'])}</code>",
        f"<b>Fuente:</b> {_esc(res['fuente'])}",
        f"<b>Timestamp base (local):</b> {_esc(res['t_base_local'])}",
        "",
        f"• <b>PM2.5 actual (t0):</b> {_esc(res['pm2_5_actual'])} µg/m³",
        f"• <b>Promedio 24 h (t+1h..t+24h):</b> {_esc(res['promedio_24h_predicho'])} µg/m³ (Δ {delta_prom:+.1f})",
        f"• <b>Máximo 24 h:</b> {_esc(res['maximo_24h_predicho'])} µg/m³ en {_esc(res['hora_pico_local'])} (Δ {delta_max:+.1f})",
        f"• <b>Categoría proyectada:</b> {_esc(cat['nombre'])} (Norma Chile 24h: 50 µg/m³ | OMS: 15 µg/m³)",
        "#Investigador #Simulacion",
    ])


def _generar_png_sim24h(seed: int, res: dict, horas_hist: int = 24) -> bytes:
    """Construye el gráfico con graficos.py: últimas 24 h simuladas + proyección 24 h."""
    df_sim = cargar_serie_horaria(CSV_DEFECTO, seed=seed, anclar_a_ahora=True).tail(horas_hist)

    idx = pd.to_datetime(df_sim.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    idx = idx.tz_convert(TZ)

    alias = {
        "pm1": ("pm1", "pm1_0"),
        "pm25": ("pm25", "pm2_5"),
        "pm10": ("pm10",),
        "temp": ("temp", "temperatura"),
        "hum": ("hum", "humedad"),
    }
    datos = {"fecha": idx}
    for clave, opciones in alias.items():
        col_encontrada = next((c for c in opciones if c in df_sim.columns), None)
        datos[clave] = (
            pd.to_numeric(df_sim[col_encontrada].values, errors="coerce")
            if col_encontrada
            else float("nan")
        )
    df_graf = pd.DataFrame(datos)

    pred_idx = pd.to_datetime([p["t"] for p in res["predicho"]], utc=True).tz_convert(TZ)
    pred_s = pd.Series([p["valor"] for p in res["predicho"]], index=pred_idx)

    titulo = f"Simulación Ñielol (últimas {horas_hist} h + proyección 24 h) · {res['modelo']} · Seed {seed}"
    buf = grafico_reporte(df_graf, titulo, pred_pm25=pred_s)
    return buf.getvalue()


def _enviar_telegram(texto: str) -> dict:
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": CHANNEL_ID, "text": texto, "parse_mode": "HTML"},
        timeout=15,
    )
    if not resp.ok:
        try:
            detalle = resp.json().get("description", resp.text)
        except Exception:
            detalle = resp.text
        raise RuntimeError(f"Telegram {resp.status_code}: {detalle}")
    return resp.json()


def _enviar_foto_telegram(png_bytes: bytes, caption: str) -> dict:
    url = f"https://api.telegram.org/bot{TOKEN}/sendPhoto"
    resp = requests.post(
        url,
        data={"chat_id": CHANNEL_ID, "caption": caption, "parse_mode": "HTML"},
        files={"photo": ("simulacion_24h.png", png_bytes, "image/png")},
        timeout=25,
    )
    if not resp.ok:
        try:
            detalle = resp.json().get("description", resp.text)
        except Exception:
            detalle = resp.text
        raise RuntimeError(f"Telegram {resp.status_code}: {detalle}")
    return resp.json()


def enviar_alerta_simulada_24h(seed: int = 42, enviar: bool = True) -> dict:
    res = predecir_proximas_24h(seed=seed)
    msg_ciu = formatear_ciudadano_sim24h(res)
    msg_inv = formatear_investigador_sim24h(res)

    if enviar:
        _enviar_telegram(msg_ciu)
        png = _generar_png_sim24h(seed, res)
        if len(msg_inv) <= 1024:
            _enviar_foto_telegram(png, msg_inv)
        else:
            _enviar_foto_telegram(png, f"📈 Simulación y pronóstico 24 h (Seed {seed})")
            _enviar_telegram(msg_inv)

    return {
        "enviado": enviar,
        "seed": seed,
        "modelo": res["modelo"],
        "nivel": res["categoria"]["nombre"],
        "promedio_24h_predicho": res["promedio_24h_predicho"],
        "mensaje_ciudadano": msg_ciu,
        "mensaje_investigador": msg_inv,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--solo-texto", action="store_true", help="Imprime los mensajes sin enviarlos a Telegram")
    args = ap.parse_args()

    salida = enviar_alerta_simulada_24h(seed=args.seed, enviar=not args.solo_texto)
    print(f"Listo (enviado={salida['enviado']}) | Nivel: {salida['nivel']} | Prom 24h: {salida['promedio_24h_predicho']} µg/m³")
    if args.solo_texto:
        print("\n--- CIUDADANO ---\n" + salida["mensaje_ciudadano"])
        print("\n--- INVESTIGADOR ---\n" + salida["mensaje_investigador"])