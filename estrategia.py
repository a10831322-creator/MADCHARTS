"""Lógica de entrada del script "MadCharts 15m + 5m v4"."""
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import config
from contexto import DIA

LONDRES = ZoneInfo("Europe/London")
M15 = 900_000
M5 = 300_000


def ema(x, n):
    k, res = 2 / (n + 1), [x[0]]
    for v in x[1:]:
        res.append(res[-1] + k * (v - res[-1]))
    return res


def atr(v, n=14):
    tr = [v[0]["h"] - v[0]["l"]]
    for p, x in zip(v, v[1:]):
        tr.append(max(x["h"] - x["l"], abs(x["h"] - p["c"]), abs(x["l"] - p["c"])))
    res = [sum(tr[:n]) / n] * min(n, len(tr))
    for t in tr[n:]:
        res.append((res[-1] * (n - 1) + t) / n)
    return res


def tendencia_btc(v1h):
    c = [x["c"] for x in v1h]
    return 1 if c[-1] > ema(c, 50)[-1] else -1


def apertura_londres(t):
    dia = datetime.fromtimestamp(t // DIA * DIA / 1000, LONDRES).date()
    return int(datetime.combine(dia, time(8), tzinfo=LONDRES).timestamp() * 1000)


def en_londres(t):
    """¿La vela de 15m que abre en t está en las 2 primeras horas de Londres?"""
    ini = apertura_londres(t)
    return ini <= t < ini + config.FBR_CONFIRMAR_MIN * 60_000


def fin_de_semana(t):
    return config.NO_WEEKEND and datetime.fromtimestamp(t / 1000, timezone.utc).weekday() >= 5


def patrones(v):
    """Patrón Baseline + candle flip en 15m de las últimas velas: [(lado, índice del flip)]."""
    if len(v) < 200:
        return []
    c = [x["c"] for x in v]
    e50, e18, e9, a = ema(c, 50), ema(c, 18), ema(c, 9), atr(v)

    def base(j):
        return e50[j], sum(c[j - 49:j + 1]) / 50

    def es_patron(j, d):
        x, p = v[j], v[j - 1]
        flip = ((p["c"] - p["o"]) * d < 0 and (x["c"] - x["o"]) * d > 0
                and (x["c"] - (p["h"] if d == 1 else p["l"])) * d > 0
                and (x["c"] - e9[j]) * d > 0 and (x["c"] - e18[j]) * d > 0)
        if not flip:
            return False

        def ruptura(k):
            previas = v[k - config.BRK_LEN:k]
            ext = max(y["h"] for y in previas) if d == 1 else min(y["l"] for y in previas)
            return (c[k] - ext) * d > 0

        def toque(k):
            hb, lb, tol = max(base(k)), min(base(k)), config.TOUCH_TOL * a[k]
            if d == 1:
                return v[k]["l"] <= hb + tol and c[k] >= lb - tol
            return v[k]["h"] >= lb - tol and c[k] <= hb + tol

        rup = next((k for k in range(config.MAX_WAIT + 1) if ruptura(j - k)), None)
        toc = next((k for k in range(config.TOUCH_BARS + 1) if toque(j - k)), None)
        if rup is None or toc is None or toc >= rup:
            return False
        seis = v[j - 5:j + 1]
        impulso = (max(y["h"] for y in seis) - x["l"] if d == 1
                   else x["h"] - min(y["l"] for y in seis))
        return impulso <= config.MAX_IMPULSE * a[j]

    res = []
    for d in (1, -1):
        for j in range(len(v) - 1, len(v) - 2 - config.WAIT_CONF, -1):
            if es_patron(j, d):
                res.append((d, j))
                break
    return res


def señales_5m(v5):
    """{t: (ruptura alcista, ruptura bajista, envolvente alcista, envolvente bajista)}"""
    res, lph, lpl = {}, None, None
    for i in range(1, len(v5)):
        if i >= 4:
            zona = v5[i - 4:i + 1]
            if zona[2]["h"] == max(y["h"] for y in zona):
                lph = zona[2]["h"]
            if zona[2]["l"] == min(y["l"] for y in zona):
                lpl = zona[2]["l"]
        x, p = v5[i], v5[i - 1]
        res[x["t"]] = (
            lph is not None and x["c"] > lph >= p["c"],
            lpl is not None and x["c"] < lpl <= p["c"],
            p["c"] < p["o"] and x["c"] > x["o"] and x["c"] > p["o"],
            p["c"] > p["o"] and x["c"] < x["o"] and x["c"] < p["o"],
        )
    return res


def confirmado_5m(v5, desde, d):
    """Estructura rota en 5m desde `desde` y último cierre al lado correcto de EMA9 y EMA18."""
    c = [x["c"] for x in v5]
    sig = señales_5m(v5)
    rota = any(s[0 if d == 1 else 1] for t, s in sig.items() if t >= desde)
    return rota and (c[-1] - ema(c, 9)[-1]) * d > 0 and (c[-1] - ema(c, 18)[-1]) * d > 0


def sesgo_ok(ctx, d):
    return not config.USE_BIAS or ctx["sesgo"] != -d


def caja_ok(ctx, d, precio):
    nivel = ctx["pwl"] if d == 1 else ctx["pwh"]
    return not config.USE_BOX or nivel is None or (precio - nivel) * d >= 0


def niveles_sesion(v15):
    """Máximo/mínimo de hoy, Asia (00-07 UTC) y Londres (08:00-16:30 Londres)."""
    t = v15[-1]["t"]
    hoy = [x for x in v15 if x["t"] // DIA == t // DIA]
    ini = apertura_londres(t)
    grupos = {"hoy": hoy,
              "asia": [x for x in hoy if x["t"] % DIA < 7 * 3_600_000],
              "londres": [x for x in hoy if ini <= x["t"] < ini + 30_600_000]}
    return {k: (max(x["h"] for x in g), min(x["l"] for x in g)) if g else None
            for k, g in grupos.items()}


def _niveles(d, entrada, extremo, atr15, v15, ctx):
    """Stop, TP1 y TP2. None si el riesgo o el ratio no valen."""
    stop = extremo - d * config.STOP_BUF * atr15
    minimo = entrada * (1 - d * config.MIN_STOP_PCT / 100)
    stop = min(stop, minimo) if d == 1 else max(stop, minimo)
    r = (entrada - stop) * d
    if r <= 0 or r > entrada * config.MAX_STOP_PCT / 100:
        return None
    alto, bajo = niveles_sesion(v15)["hoy"]
    dia = alto if d == 1 else bajo
    tp1 = dia if (dia - entrada) * d >= 0.5 * r else entrada + d * r
    ayer = ctx["pdh"] if d == 1 else ctx["pdl"]
    tp2 = ayer if (ayer - tp1) * d > 0 else entrada + d * max(2.0, config.MIN_RR) * r
    if (tp2 - entrada) * d < config.MIN_RR * r:
        return None
    return {"lado": d, "entrada": entrada, "stop": stop, "tp1": tp1, "tp2": tp2, "r": r}


def baseline(v15, v5, v1h, ctx, d, j, btc):
    """Devuelve (señal o None, "esperar" si solo falta la confirmación de 5m)."""
    precio = v15[-1]["c"]
    c1 = [x["c"] for x in v1h]
    if config.USE_H1 and (c1[-1] - ema(c1, 50)[-1]) * d <= 0:
        return None, False
    if config.USE_BTC and btc != d:
        return None, False
    if not sesgo_ok(ctx, d) or not caja_ok(ctx, d, precio):
        return None, False
    if not confirmado_5m(v5, v15[j]["t"], d):
        return None, True
    zona = v15[j - 1:]
    extremo = min(x["l"] for x in zona) if d == 1 else max(x["h"] for x in zona)
    s = _niveles(d, precio, extremo, atr(v15)[-1], v15, ctx)
    return (s and {**s, "tipo": "BASELINE", "patron": v15[j]["t"]}), False


def ruptura_falsa(v15, v5, ctx):
    """Barrida en la 1ª hora de Londres, a favor del sesgo, confirmada en 5m."""
    x = v15[-1]
    t, d = x["t"], ctx["sesgo"]
    if not d or not en_londres(t) or not caja_ok(ctx, d, x["c"]):
        return None
    ini = apertura_londres(t)
    hoy = [y for y in v15 if y["t"] // DIA == t // DIA]
    londres = [y for y in hoy if y["t"] >= ini]
    hora1 = [y for y in londres if y["t"] < ini + 3_600_000]
    asia = [y for y in hoy if y["t"] % DIA < 7 * 3_600_000]
    antes = [y for y in hoy if y["t"] < ini]
    # Un corto (d=-1) trabaja con máximos; un largo, con mínimos
    k, peor = ("l", min) if d == 1 else ("h", max)
    niveles = {}
    if asia:
        niveles["Asia"] = peor(y[k] for y in asia)
    if antes:
        niveles["el día antes de Londres"] = peor(y[k] for y in antes)
    niveles["el día anterior"] = ctx["pdl" if d == 1 else "pdh"]
    if ctx["pwh"] is not None:
        niveles["la semana anterior"] = ctx["pwl" if d == 1 else "pwh"]
    if not hora1:
        return None
    barrida = peor(y[k] for y in hora1)
    tomados = [n for n, v in niveles.items() if (v - barrida) * d > 0 and (x["c"] - v) * d > 0]
    if not tomados:
        return None
    sig = señales_5m(v5)
    ruptura = any(sig.get(t + i * M5, (0, 0))[0 if d == 1 else 1] for i in range(3))
    envolvente = any(s[2 if d == 1 else 3] for tt, s in sig.items() if tt >= t - M15)
    if not ruptura or not envolvente:
        return None
    s = _niveles(d, x["c"], peor(y[k] for y in londres), atr(v15)[-1], v15, ctx)
    return s and {**s, "tipo": "RUPTURA FALSA", "barrida": ", ".join(tomados)}
