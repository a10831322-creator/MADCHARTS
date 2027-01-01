"""Cliente firmado de BingX perpetuos USDT-M. Las órdenes (POST) nunca se reintentan."""
import hashlib
import hmac
import time
from decimal import Decimal
from urllib.parse import quote

import requests

import config

BASES = {"demo": "https://open-api-vst.bingx.com", "real": "https://open-api.bingx.com"}


class ErrorBingX(RuntimeError):
    pass


class ErrorRed(ErrorBingX):
    """Fallo pasajero (red, saturación): no se sabe si BingX recibió la petición."""


PASAJEROS = (80012, 100410, 100500)  # servicio no disponible, límite de peticiones, error interno


def texto(v):
    """Números sin notación científica: una moneda barata daría '1.2e-05'."""
    if isinstance(v, float):
        s = format(Decimal(repr(v)), "f")
        return s.rstrip("0").rstrip(".") if "." in s else s
    return str(v)


def diagnostico():
    """Pistas sobre las claves sin mostrar ni un carácter de ellas."""
    t = (f"BINGX_API_KEY tiene {len(config.API_KEY)} caracteres y "
         f"BINGX_API_SECRET {len(config.API_SECRET)}.")
    if config.API_KEY == config.API_SECRET:
        t += " Son IGUALES: has pegado la misma clave en las dos variables."
    return t


def firmar(params, secreto):
    """Firma la cadena sin codificar; envía los valores codificados (el stopLoss es JSON)."""
    params = {k: texto(v) for k, v in params.items()}
    claves = sorted(params)
    crudo = "&".join(f"{k}={params[k]}" for k in claves)
    firma = hmac.new(secreto.encode(), crudo.encode(), hashlib.sha256).hexdigest()
    return "&".join(f"{k}={quote(params[k], safe='')}" for k in claves) + f"&signature={firma}"


def pedir(metodo, ruta, **params):
    params["timestamp"] = int(time.time() * 1000)
    params["recvWindow"] = 5000
    cuerpo = firmar(params, config.API_SECRET)
    url = BASES[config.MODO] + ruta
    cabeceras = {"X-BX-APIKEY": config.API_KEY}
    try:
        if metodo == "POST":
            cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
            r = requests.post(url, data=cuerpo, headers=cabeceras, timeout=10)
        else:
            r = requests.request(metodo, f"{url}?{cuerpo}", headers=cabeceras, timeout=10)
        d = r.json()
    except (requests.RequestException, ValueError) as e:
        raise ErrorRed(f"{ruta}: {type(e).__name__}") from None  # sin URL ni firma
    if d.get("code") != 0:
        clase = ErrorRed if d.get("code") in PASAJEROS else ErrorBingX
        raise clase(f"{ruta}: {d.get('code')} {d.get('msg')}")
    return d.get("data")


def equity():
    d = pedir("GET", "/openApi/swap/v3/user/balance")
    filas = d if isinstance(d, list) else [d.get("balance", d)]
    activo = "VST" if config.MODO == "demo" else "USDT"
    for f in filas:
        if f.get("asset") == activo:
            return float(f["equity"])
    raise ErrorBingX(f"No hay saldo {activo}")


def posiciones():
    """{símbolo: [posiciones abiertas]}"""
    res = {}
    for p in pedir("GET", "/openApi/swap/v2/user/positions") or []:
        cantidad = float(p.get("positionAmt") or 0)
        if not cantidad:
            continue
        lado = {"LONG": 1, "SHORT": -1}.get(p.get("positionSide"))
        if lado is None:  # unidireccional (BOTH): si no es negativa, no se sabe el sentido (0)
            lado = -1 if cantidad < 0 else 0
        res.setdefault(p["symbol"], []).append(
            {"lado": lado, "cantidad": abs(cantidad), "precio": float(p["avgPrice"])})
    return res


def cobertura():
    d = pedir("GET", "/openApi/swap/v1/positionSide/dual")
    return str(d.get("dualSidePosition")).lower() == "true"


def contrato(simbolo):
    d = pedir("GET", "/openApi/swap/v2/quote/contracts", symbol=simbolo)
    c = next(x for x in d if x["symbol"] == simbolo)
    return {"dec_cant": int(c.get("quantityPrecision", 0)),
            "dec_precio": int(c.get("pricePrecision", 6)),
            "min_cant": float(c.get("tradeMinQuantity") or 0),
            "min_usdt": float(c.get("tradeMinUSDT") or 2)}


def precio_marca(simbolo):
    d = pedir("GET", "/openApi/swap/v2/quote/premiumIndex", symbol=simbolo)
    return float((d[0] if isinstance(d, list) else d)["markPrice"])


def ajustar_cuenta(simbolo, lado_pos):
    pedir("POST", "/openApi/swap/v2/trade/marginType", symbol=simbolo, marginType="ISOLATED")
    pedir("POST", "/openApi/swap/v2/trade/leverage", symbol=simbolo, side=lado_pos,
          leverage=config.APALANCAMIENTO)


def orden(**params):
    return pedir("POST", "/openApi/swap/v2/trade/order", **params)


def stops(simbolo, lado):
    """Órdenes stop que protegen ese sentido (1 largo, -1 corto)."""
    d = pedir("GET", "/openApi/swap/v2/trade/openOrders", symbol=simbolo)
    suyos = (None, "", "BOTH", "LONG" if lado == 1 else "SHORT")
    return [o for o in (d or {}).get("orders", [])
            if o.get("type") == "STOP_MARKET" and o.get("positionSide") in suyos]


def cancelar(simbolo, orden_id):
    pedir("DELETE", "/openApi/swap/v2/trade/order", symbol=simbolo, orderId=orden_id)
