"""Prueba el envío de la alerta dual ([CIU-REAL] e [INV-REAL]) al canal."""
import asyncio
from datetime import timedelta

from telegram import Bot

from tools.alertas_telegram.bot import enviar_alerta_dual
from tools.alertas_telegram.config import CHANNEL_ID, TOKEN
from tools.alertas_telegram.db import ahora, leer


async def main():
    t = ahora()
    df = leer(t - timedelta(days=30), t)
    print(f"{len(df)} filas leídas en los últimos 30 días")
    if df.empty:
        print("Sin datos en los últimos 30 días. Revisa DB_TABLE y NODO_ID en el .env.")
        return
    recientes = df.tail(12)
    print(f"Último registro encontrado: {recientes['fecha'].max()}")
    async with Bot(TOKEN) as bot:
        await enviar_alerta_dual(bot, CHANNEL_ID, recientes, ventana_min=60)
    print("Alertas [CIU-REAL] y [INV-REAL] enviadas al canal.")


asyncio.run(main())