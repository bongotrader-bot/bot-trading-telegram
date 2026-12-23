import os, json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import yfinance as yf
import requests

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
ESTADO = "estado.json"

# nombre: (simbolo, valor_pip, decimales, sl_pips). El oro va primero.
MERCADOS = {
    "⭐ ORO (futuros)": ("GC=F", 0.10, 2, 40),
    "EUR/USD": ("EURUSD=X", 0.0001, 5, 30),
    "Nasdaq": ("NQ=F", 1.0, 2, 30),
    "Bitcoin": ("BTC-USD", 1.0, 2, 30),
}

def enviar(msg):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": CHAT_ID, "text": msg}, timeout=10)
    if not r.ok:
        raise RuntimeError(f"Telegram respondió {r.status_code}")

def cerradas(df, minutos):
    """Quita la vela que todavía se está formando."""
    limite = datetime.now(timezone.utc) - timedelta(minutes=minutos)
    return df[df.index <= limite]

def zonas_fuertes(h1, ancho):
    """Zonas donde el precio giró 2 o más veces (velas de 1 hora)."""
    giros = []
    for i in range(5, len(h1) - 5):
        tramo = h1.iloc[i - 5:i + 6]
        if h1["High"].iloc[i] == tramo["High"].max():
            giros.append(float(h1["High"].iloc[i]))
        if h1["Low"].iloc[i] == tramo["Low"].min():
            giros.append(float(h1["Low"].iloc[i]))
    grupos = []
    for g in sorted(giros):
        if grupos and g - grupos[-1][0] <= ancho:
            grupos[-1].append(g)
        else:
            grupos.append([g])
    return [sum(z) / len(z) for z in grupos if len(z) >= 2]

def analizar(nombre, simbolo, pip, dec, sl_pips, estado):
    t = yf.Ticker(simbolo)
    h1 = cerradas(t.history(period="30d", interval="1h"), 60)
    m5 = cerradas(t.history(period="5d", interval="5m"), 5)
    if len(h1) < 50 or len(m5) < 3:
        return
    hora = m5.index[-1]
    if datetime.now(timezone.utc) - hora > timedelta(minutes=45):
        return  # mercado cerrado o datos viejos

    previa, rechazo, confirma = (m5.iloc[i] for i in (-3, -2, -1))
    sl_dist = sl_pips * pip
    precio = float(confirma["Close"])
    cuerpo = abs(rechazo["Close"] - rechazo["Open"])
    mecha_abajo = min(rechazo["Open"], rechazo["Close"]) - rechazo["Low"]
    mecha_arriba = rechazo["High"] - max(rechazo["Open"], rechazo["Close"])
    envuelve_alza = (rechazo["Close"] > previa["Open"] and rechazo["Open"] <= previa["Close"]
                     and previa["Close"] < previa["Open"])
    envuelve_baja = (rechazo["Close"] < previa["Open"] and rechazo["Open"] >= previa["Close"]
                     and previa["Close"] > previa["Open"])

    for zona in zonas_fuertes(h1, sl_dist):
        compra = (previa["Close"] > zona and rechazo["Low"] <= zona < rechazo["Close"]
                  and (mecha_abajo > cuerpo or envuelve_alza)
                  and precio > rechazo["Close"]
                  and precio - rechazo["Low"] < sl_dist)
        venta = (previa["Close"] < zona and rechazo["High"] >= zona > rechazo["Close"]
                 and (mecha_arriba > cuerpo or envuelve_baja)
                 and precio < rechazo["Close"]
                 and rechazo["High"] - precio < sl_dist)
        if not (compra or venta):
            continue
        clave = f"{simbolo}-{'C' if compra else 'V'}"
        ultima = estado.get(clave)
        if ultima and hora - datetime.fromisoformat(ultima) < timedelta(hours=1):
            return  # ya se avisó hace poco
        d = 1 if compra else -1
        hora_col = hora.astimezone(ZoneInfo("America/Bogota")).strftime("%H:%M")
        enviar(f"{'🟢 COMPRA' if compra else '🔴 VENTA'} — {nombre}\n"
               f"Zona: {zona:.{dec}f}\n"
               f"Entrada: {precio:.{dec}f}\n"
               f"SL: {precio - d * sl_dist:.{dec}f} ({sl_pips} pips)\n"
               f"TP 1:3: {precio + d * sl_dist * 3:.{dec}f} ({sl_pips * 3} pips)\n"
               f"Vela: {hora_col} COL. Confirma en tu gráfico antes de entrar.")
        estado[clave] = hora.isoformat()
        return

if __name__ == "__main__":
    try:
        with open(ESTADO) as f:
            estado = json.load(f)
    except (OSError, ValueError):
        estado = {}

    ahora = datetime.now(ZoneInfo("America/Bogota"))
    if ahora.hour >= 8 and estado.get("aviso") != str(ahora.date()):
        enviar("✅ Bot activo. Prioridad: ORO.")
        estado["aviso"] = str(ahora.date())

    for nombre, datos in MERCADOS.items():
        try:
            analizar(nombre, *datos, estado)
        except Exception as e:
            print(f"Error en {nombre}: {e}")

    with open(ESTADO, "w") as f:
        json.dump(estado, f)
