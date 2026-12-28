import os, json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import pandas as pd
import requests

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
ESTADO = "estado.json"
COL = ZoneInfo("America/Bogota")

API_KEY = os.environ["TWELVE_API_KEY"]

# ORO CFD (spot)
NOMBRE, SIMBOLO, PIP, SL_PIPS = "ORO CFD (XAU/USD)", "XAU/USD", 0.10, 40
# Si tu bróker marca distinto, pon aquí: precio del bróker - precio del bot
AJUSTE = 0.0
SL = SL_PIPS * PIP

def enviar(msg):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      json={"chat_id": CHAT_ID, "text": msg}, timeout=10)
    if not r.ok:
        raise RuntimeError(f"Telegram respondió {r.status_code}")

def cerradas(df, minutos):
    limite = datetime.now(timezone.utc) - timedelta(minutes=minutos)
    return df[df.index <= limite]

def velas(intervalo, cantidad):
    try:
        r = requests.get("https://api.twelvedata.com/time_series", timeout=20, params={
            "symbol": SIMBOLO, "interval": intervalo, "outputsize": cantidad,
            "timezone": "UTC", "apikey": API_KEY})
        datos = r.json()
    except Exception as e:  # sin mostrar la dirección, que lleva la clave
        raise RuntimeError(f"Sin conexión con Twelve Data ({type(e).__name__})") from None
    if "values" not in datos:
        raise RuntimeError(f"Twelve Data: {datos.get('message', 'sin datos')}")
    df = pd.DataFrame(datos["values"])
    df.index = pd.to_datetime(df["datetime"], utc=True)
    df = df.rename(columns=str.capitalize)[["Open", "High", "Low", "Close"]]
    return df.astype(float).sort_index() + AJUSTE

def zonas_fuertes(h1):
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
        if grupos and g - grupos[-1][0] <= SL:
            grupos[-1].append(g)
        else:
            grupos.append([g])
    return [sum(z) / len(z) for z in grupos if len(z) >= 2]

def detectar(m5, i, zonas):
    """Revisa si la vela i confirma un rechazo. Devuelve (dirección, zona, cabe_en_SL)."""
    previa, rechazo, confirma = m5.iloc[i - 2], m5.iloc[i - 1], m5.iloc[i]
    precio = float(confirma["Close"])
    cuerpo = abs(rechazo["Close"] - rechazo["Open"])
    abajo = min(rechazo["Open"], rechazo["Close"]) - rechazo["Low"]
    arriba = rechazo["High"] - max(rechazo["Open"], rechazo["Close"])
    env_alza = (previa["Close"] < previa["Open"] and rechazo["Close"] > previa["Open"]
                and rechazo["Open"] <= previa["Close"])
    env_baja = (previa["Close"] > previa["Open"] and rechazo["Close"] < previa["Open"]
                and rechazo["Open"] >= previa["Close"])
    for zona in zonas:
        if (previa["Close"] > zona and rechazo["Low"] <= zona < rechazo["Close"]
                and (abajo > cuerpo or env_alza) and precio > rechazo["Close"]):
            return 1, zona, precio - rechazo["Low"] < SL
        if (previa["Close"] < zona and rechazo["High"] >= zona > rechazo["Close"]
                and (arriba > cuerpo or env_baja) and precio < rechazo["Close"]):
            return -1, zona, rechazo["High"] - precio < SL
    return 0, None, False

def hora_col(t):
    return t.astimezone(COL).strftime("%H:%M")

def analizar(estado):
    h1 = cerradas(velas("1h", 500), 60)
    m5 = cerradas(velas("5min", 1440), 5)
    if len(h1) < 50 or len(m5) < 10:
        raise RuntimeError("No llegaron suficientes datos")
    if datetime.now(timezone.utc) - m5.index[-1] > timedelta(minutes=45):
        print("Mercado cerrado o datos viejos")
        return
    zonas = zonas_fuertes(h1)
    precio = float(m5["Close"].iloc[-1])
    ahora = datetime.now(timezone.utc)

    # Revisa las últimas 6 velas (30 min), no solo la última
    for i in range(len(m5) - 6, len(m5)):
        d, zona, cabe = detectar(m5, i, zonas)
        if not d or not cabe:
            continue
        entrada = float(m5["Close"].iloc[i])
        sl, tp = entrada - d * SL, entrada + d * SL * 3
        despues = m5.iloc[i + 1:]
        tocado = len(despues) and (despues["Low"].min() <= sl if d == 1
                                   else despues["High"].max() >= sl)
        if tocado or abs(precio - entrada) > SL / 2:
            continue  # ya es tarde para entrar
        clave = "C" if d == 1 else "V"
        ultima = estado.get(clave)
        if ultima and m5.index[i] - datetime.fromisoformat(ultima) < timedelta(hours=1):
            continue
        enviar(f"{'🟢 COMPRA' if d == 1 else '🔴 VENTA'} {NOMBRE}\n"
               f"Zona: {zona:.2f}\nEntrada: {entrada:.2f}\nSL: {sl:.2f}\nTP 1:3: {tp:.2f}\n"
               f"Vela: {hora_col(m5.index[i])} COL. Confirma en tu gráfico.")
        estado[clave] = m5.index[i].isoformat()

    # Reporte cada hora
    ultimo = estado.get("reporte")
    if not ultimo or ahora - datetime.fromisoformat(ultimo) >= timedelta(minutes=60):
        hallazgos = [detectar(m5, i, zonas) for i in range(2, len(m5))]
        validas = sum(1 for d, _, c in hallazgos if d and c)
        grandes = sum(1 for d, _, c in hallazgos if d and not c)
        abajo = max((z for z in zonas if z < precio), default=None)
        arriba = min((z for z in zonas if z > precio), default=None)
        fmt = lambda z: f"{z:.2f}" if z else "ninguna"
        enviar(f"📊 Reporte {NOMBRE}\nPrecio: {precio:.2f} (vela {hora_col(m5.index[-1])} COL)\n"
               f"Compra cerca: {fmt(abajo)}\nVenta cerca: {fmt(arriba)}\n"
               f"Revisión de los últimos 5 días:\n"
               f"• Entradas que cumplían: {validas}\n"
               f"• Descartadas por necesitar más de {SL_PIPS} pips: {grandes}")
        estado["reporte"] = ahora.isoformat()
        
    print(f"OK | Precio: {precio:.2f} | Zonas: {len(zonas)} | Reporte en estado: {estado.get('reporte')}")

if __name__ == "__main__":
    try:
        with open(ESTADO) as f:
            estado = json.load(f)
    except (OSError, ValueError):
        estado = {}
    fallo = None
    try:
        analizar(estado)
    except Exception as e:
        fallo = e
        enviar(f"⚠️ El bot falló: {type(e).__name__}: {str(e)[:200]}")
    with open(ESTADO, "w") as f:
        json.dump(estado, f)
    if fallo:
        raise SystemExit(1)  # queda en rojo en Actions
