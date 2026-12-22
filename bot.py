import os
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

MERCADOS = {
    "Oro (XAU/USD)": ("GC=F", 0.10, 2, 30),
    "EUR/USD": ("EURUSD=X", 0.0001, 5, 30),
    "Nasdaq (NQ=F)": ("NQ=F", 1.0, 2, 30),
    "Bitcoin (BTC/USD)": ("BTC-USD", 1.0, 2, 30),
}

def enviar_telegram(msg):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(
        url,
        json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"},
        timeout=10,
    )

def analizar_mercado(nombre, simbolo, valor_pip, decimales, sl_pips):
    ticker = yf.Ticker(simbolo)
    m15 = ticker.history(period="5d", interval="15m")
    if m15 is None or m15.empty or len(m15) < 25:
        return

    precio = round(float(m15["Close"].iloc[-1]), decimales)
    high_m15 = float(m15["High"].iloc[-15:-1].max())
    low_m15 = float(m15["Low"].iloc[-15:-1].min())
    rango = max(high_m15 - low_m15, valor_pip)

    ema_rapida = float(m15["Close"].ewm(span=9).mean().iloc[-1])
    ema_lenta = float(m15["Close"].ewm(span=21).mean().iloc[-1])
    posicion_rango = (precio - low_m15) / rango
    sl_dist = sl_pips * valor_pip

    if ema_rapida > ema_lenta and posicion_rango <= 0.55:
        sl = round(precio - sl_dist, decimales)
        tp1 = round(precio + sl_dist * 3, decimales)
        tp2 = round(precio + sl_dist * 5, decimales)
        enviar_telegram(
            f"🟢 *SEÑAL COMPRA — {nombre}* (`{simbolo}`)\n"
            f"• Entrada: `{precio}`\n"
            f"• SL: `{sl}`\n"
            f"• Parcial 1:3: `{tp1}`\n"
            f"• TP 1:5: `{tp2}`\n"
            f"• Posición en rango: `{round(posicion_rango * 100, 1)}%`"
        )
    elif ema_rapida < ema_lenta and posicion_rango >= 0.45:
        sl = round(precio + sl_dist, decimales)
        tp1 = round(precio - sl_dist * 3, decimales)
        tp2 = round(precio - sl_dist * 5, decimales)
        enviar_telegram(
            f"🔴 *SEÑAL VENTA — {nombre}* (`{simbolo}`)\n"
            f"• Entrada: `{precio}`\n"
            f"• SL: `{sl}`\n"
            f"• Parcial 1:3: `{tp1}`\n"
            f"• TP 1:5: `{tp2}`\n"
            f"• Posición en rango: `{round(posicion_rango * 100, 1)}%`"
        )

if __name__ == "__main__":
    ahora_col = datetime.now(ZoneInfo("America/Bogota"))

    # Aviso diario de estado entre las 8:00 y las 8:14 a.m. (hora Colombia)
    if ahora_col.hour == 8 and ahora_col.minute < 15:
        enviar_telegram(
            f"✅ *Bot activo y vigilando mercados*\n"
            f"• Fecha: `{ahora_col.strftime('%Y-%m-%d %H:%M')}` (COL)\n"
            f"• Activos: Oro, EUR/USD, Nasdaq y Bitcoin"
        )

    for nombre, (simbolo, valor_pip, decimales, sl_pips) in MERCADOS.items():
        analizar_mercado(nombre, simbolo, valor_pip, decimales, sl_pips)
