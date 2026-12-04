import asyncio
import logging
from datetime import time, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

import pandas as pd
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes

from tools.alertas_telegram.analisis import (
    mensaje_alerta_ciudadano,
    mensaje_alerta_investigador,
    nivel,
    pronostico,
    resumen,
    texto_resumen,
)
from tools.alertas_telegram.config import (
    CHANNEL_ID,
    COOLDOWN_MIN,
    DIA_SEMANAL,
    HORA_DIARIO,
    HORA_SEMANAL,
    INTERVALO_ALERTA_S,
    PERMITIDOS,
    TOKEN,
    TZ,
    VARIABLES,
    VENTANA_ALERTA_MIN,
)
from tools.alertas_telegram.db import ahora, leer, leer_ultima_prediccion
from tools.alertas_telegram.graficos import grafico_reporte

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
log = logging.getLogger("bot")
HTML = ParseMode.HTML


# ---------- utilidades ----------
def autorizado(func):
    """Si ALLOWED_IDS está definido, solo esos chats/usuarios pueden usar comandos."""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if PERMITIDOS:
            ids = {update.effective_chat.id}
            if update.effective_user:
                ids.add(update.effective_user.id)
            if not ids & PERMITIDOS:
                return
        return await func(update, context)
    return wrapper


def _hhmm(valor: str) -> time:
    h, m = valor.split(":")
    return time(int(h), int(m), tzinfo=ZoneInfo(TZ))


async def enviar_reporte(bot, chat_id, df, titulo: str):
    if df.empty:
        await bot.send_message(chat_id, f"⚠️ {titulo}: sin datos en el periodo.")
        return
    texto = texto_resumen(titulo, resumen(df))
    png = await asyncio.to_thread(grafico_reporte, df, titulo)
    if len(texto) <= 1024:
        await bot.send_photo(chat_id, png, caption=texto, parse_mode=HTML)
    else:
        await bot.send_photo(chat_id, png, caption=f"📊 {titulo}")
        await bot.send_message(chat_id, texto, parse_mode=HTML)


async def enviar_alerta_dual(bot, chat_id, df, ventana_min: int = VENTANA_ALERTA_MIN) -> bool:
    if df.empty or df["pm25"].dropna().empty:
        return False

    pred_1h = await asyncio.to_thread(leer_ultima_prediccion, "pm2_5")
    msg_ciu = mensaje_alerta_ciudadano(df, pred_1h=pred_1h, codigo="CIU-REAL")
    msg_inv = mensaje_alerta_investigador(df, pred_1h=pred_1h, ventana_min=ventana_min, codigo="INV-REAL")

    # 1) Aviso ciudadano (solo texto)
    await bot.send_message(chat_id, msg_ciu, parse_mode=HTML)

    # 2) Reporte técnico con gráfico de las últimas 24 h reales (+ predicción 1 h)
    t = ahora()
    df_graf = await asyncio.to_thread(leer, t - timedelta(hours=24), t)
    if df_graf.empty:
        df_graf = df

    pred_s = None
    if pred_1h is not None and pred_1h.get("fecha") is not None:
        ts_pred = pd.Timestamp(pred_1h["fecha"])
        if ts_pred.tzinfo is None:
            ts_pred = ts_pred.tz_localize(TZ)
        else:
            ts_pred = ts_pred.tz_convert(TZ)
        pred_s = pd.Series([pred_1h["valor"]], index=[ts_pred])

    titulo_graf = f"Alerta real Temuco (últimas 24 h) – {t:%d/%m/%Y %H:%M}"
    png = await asyncio.to_thread(grafico_reporte, df_graf, titulo_graf, pred_s)

    if len(msg_inv) <= 1024:
        await bot.send_photo(chat_id, png, caption=msg_inv, parse_mode=HTML)
    else:
        await bot.send_photo(chat_id, png, caption=f"📈 {titulo_graf}")
        await bot.send_message(chat_id, msg_inv, parse_mode=HTML)

    return True


# ---------- comandos ----------
@autorizado
async def cmd_ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🌿 Monitoreo ambiental\n\n"
        "/estado_actual – valores de los últimos minutos\n"
        "/pronostico – proyección de PM2.5 y PM10 (próximas 6 h)\n"
        "/reporte_hoy – resumen y gráfico del día\n"
    )


@autorizado
async def cmd_estado_actual(update: Update, context: ContextTypes.DEFAULT_TYPE):
    df = await asyncio.to_thread(leer, ahora() - timedelta(minutes=15))
    if df.empty:
        await update.message.reply_text("⚠️ Sin datos en los últimos 15 minutos.")
        return
    lineas = [f"📡 <b>Estado actual</b> (prom. 15 min, último dato {df['fecha'].max():%H:%M})", ""]
    for var, cfg in VARIABLES.items():
        s = df[var].dropna()
        if s.empty:
            continue
        v = s.mean()
        marca = nivel(var, v) if cfg["norma"] is not None or cfg["critico"] is not None else "•"
        lineas.append(f"{marca} <b>{cfg['nombre']}</b>: {v:.1f} {cfg['unidad']}")
    lineas.append("\n🟢 normal · 🟡 sobre norma · 🔴 nivel crítico")
    await update.message.reply_text("\n".join(lineas), parse_mode=HTML)


@autorizado
async def cmd_reporte_hoy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = ahora()
    inicio = t.replace(hour=0, minute=0, second=0, microsecond=0)
    df = await asyncio.to_thread(leer, inicio)
    await enviar_reporte(context.bot, update.effective_chat.id, df, f"Reporte de hoy ({t:%d/%m/%Y})")


@autorizado
async def cmd_pronostico(update: Update, context: ContextTypes.DEFAULT_TYPE):
    df = await asyncio.to_thread(leer, ahora() - timedelta(days=7))
    lineas = ["🔮 <b>Pronóstico próximas 6 h</b>", ""]
    hay = False
    for var in ("pm25", "pm10"):
        pred = pronostico(df, var) if not df.empty else None
        if pred is None:
            continue
        hay = True
        cfg = VARIABLES[var]
        lineas.append(f"<b>{cfg['nombre']}</b>")
        for t, v in pred.items():
            lineas.append(f"  {t:%H:%M} → {v:.0f} {cfg['unidad']} {nivel(var, v)}")
        lineas.append("")
    if not hay:
        await update.message.reply_text("⚠️ No hay datos recientes suficientes para proyectar.")
        return
    lineas.append("ℹ️ Proyección estadística (tendencia + perfil horario de 7 días), no un modelo meteorológico.")
    await update.message.reply_text("\n".join(lineas), parse_mode=HTML)


# ---------- tareas programadas ----------
async def job_reporte_diario(context: ContextTypes.DEFAULT_TYPE):
    t = ahora()
    df = await asyncio.to_thread(leer, t - timedelta(hours=24), t)
    await enviar_reporte(context.bot, CHANNEL_ID, df, f"Reporte diario – {t:%d/%m/%Y}")


async def job_reporte_semanal(context: ContextTypes.DEFAULT_TYPE):
    t = ahora()
    df = await asyncio.to_thread(leer, t - timedelta(days=7), t)
    await enviar_reporte(context.bot, CHANNEL_ID, df,
                         f"Reporte semanal – {(t - timedelta(days=7)):%d/%m} al {t:%d/%m/%Y}")


async def job_alertas(context: ContextTypes.DEFAULT_TYPE):
    t = ahora()
    df = await asyncio.to_thread(leer, t - timedelta(minutes=VENTANA_ALERTA_MIN))
    if df.empty:
        return
    estado = context.bot_data.setdefault("alertas", {})
    enviada_en_ciclo = False

    for var, cfg in VARIABLES.items():
        if cfg["critico"] is None:
            continue
        s = df[var].dropna()
        if s.empty:
            continue
        valor = s.mean()
        prev = estado.get(var, {"activa": False, "ultimo": None})

        if valor >= cfg["critico"]:
            repetir = prev["ultimo"] is None or t - prev["ultimo"] > timedelta(minutes=COOLDOWN_MIN)
            if not prev["activa"] or repetir:
                if not enviada_en_ciclo:
                    enviada_en_ciclo = await enviar_alerta_dual(
                        context.bot, CHANNEL_ID, df, ventana_min=VENTANA_ALERTA_MIN
                    )
                if enviada_en_ciclo:
                    estado[var] = {"activa": True, "ultimo": t}
        elif prev["activa"] and valor < cfg["critico"] * 0.9:  # histéresis 10 %
            await context.bot.send_message(
                CHANNEL_ID,
                f"✅ <b>{cfg['nombre']}</b> bajó del umbral crítico: {valor:.1f} {cfg['unidad']}",
                parse_mode=HTML,
            )
            estado[var] = {"activa": False, "ultimo": None}


# ---------- arranque ----------
async def post_init(app: Application):
    await app.bot.set_my_commands([
        ("estado_actual", "Valores actuales"),
        ("pronostico", "Proyección próximas 6 h"),
        ("reporte_hoy", "Resumen y gráfico del día"),
        ("ayuda", "Lista de comandos"),
    ])


def main():
    app = ApplicationBuilder().token(TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler(["start", "ayuda"], cmd_ayuda))
    app.add_handler(CommandHandler("estado_actual", cmd_estado_actual))
    app.add_handler(CommandHandler("reporte_hoy", cmd_reporte_hoy))
    app.add_handler(CommandHandler("pronostico", cmd_pronostico))

    jq = app.job_queue
    jq.run_daily(job_reporte_diario, time=_hhmm(HORA_DIARIO), name="reporte_diario")
    jq.run_daily(job_reporte_semanal, time=_hhmm(HORA_SEMANAL), days=(DIA_SEMANAL,), name="reporte_semanal")
    jq.run_repeating(job_alertas, interval=INTERVALO_ALERTA_S, first=10, name="alertas")

    log.info("Bot iniciado")
    app.run_polling()


if __name__ == "__main__":
    main()