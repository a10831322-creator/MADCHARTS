"""Datos públicos de futuros perpetuos USDT-M de BingX (sin API key)."""
import re
import threading
import time

import requests

import config

BASE = "https://open-api.bingx.com"
DUR = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000}
NO_CRIPTO = re.compile(r"^NC(SK|FX|CO|SI)")  # acciones, divisas, materias primas, índices

_lock = threading.Lock()
_siguiente = 0.0


def _turno():
    global _siguiente
    with _lock:
        ahora = time.monotonic()
        t = max(ahora, _siguiente)
        _siguiente = t + 1 / config.PETICIONES_POR_SEGUNDO
    time.sleep(max(0, t - ahora))


def _get(ruta, **params):
    error = None
    for intento in range(3):
        _turno()
        try:
            params["timestamp"] = int(time.time() * 1000)
            r = requests.get(BASE + ruta, params=params, timeout=15)
            r.raise_for_status()
            d = r.json()
            if d.get("code") == 0:
                return d["data"]
            error = f"{d.get('code')}: {d.get('msg')}"
        except (requests.RequestException, ValueError) as e:
            error = str(e)
        time.sleep(2 * (intento + 1))
    raise RuntimeError(f"BingX {ruta}: {error}")


def simbolos():
    """{símbolo: tamaño del tick}"""
    res = {}
    for c in _get("/openApi/swap/v2/quote/contracts"):
        s = c["symbol"]
        if not s.endswith("-USDT") or int(c.get("status", 1)) != 1:
            continue
        if config.SOLO_CRIPTO and NO_CRIPTO.match(s):
            continue
        res[s] = 10 ** -int(c.get("pricePrecision", 6))
    if config.VOLUMEN_MINIMO > 0:
        vol = {t["symbol"]: float(t.get("quoteVolume") or 0)
               for t in _get("/openApi/swap/v2/quote/ticker")}
        res = {s: v for s, v in res.items() if vol.get(s, 0) >= config.VOLUMEN_MINIMO}
    return res


def velas(simbolo, intervalo, limite, corte):
    """Velas ya cerradas antes de `corte` (ms), de la más antigua a la más nueva."""
    datos = _get("/openApi/swap/v3/quote/klines", symbol=simbolo, interval=intervalo,
                 limit=limite, endTime=corte - 1)
    v = [{"t": int(x["time"]), "o": float(x["open"]), "h": float(x["high"]),
          "l": float(x["low"]), "c": float(x["close"])} for x in datos]
    return sorted((x for x in v if x["t"] + DUR[intervalo] <= corte), key=lambda x: x["t"])
