"""False break reversal: día 1 ruptura falsa, día 2 barrida en Londres + confirmación en 5m."""
from datetime import datetime, time
from zoneinfo import ZoneInfo

import config
from estrategia import DIA, atr

LONDRES = ZoneInfo("Europe/London")
HORA = 3_600_000
VELA = 300_000


def apertura_londres(t):
    """08:00 de Londres (ms) del día UTC de `t`; se ajusta solo al horario de verano."""
    dia = datetime.fromtimestamp(t // DIA * DIA / 1000, LONDRES).date()
    return int(datetime.combine(dia, time(8), tzinfo=LONDRES).timestamp() * 1000)


def en_ventana(corte):
    t = corte - VELA  # apertura de la última vela cerrada
    inicio = apertura_londres(t)
    if config.NO_WEEKEND and datetime.fromtimestamp(t / 1000, LONDRES).weekday() >= 5:
        return False
    return inicio <= t < inicio + config.FBR_CONFIRMAR_MIN * 60_000


def dia_uno(v1h, t):
    """Mira ayer contra anteayer (días UTC). lado -1: barrió el máximo, cerró dentro y en rojo.
    lado 1: barrió el mínimo, cerró dentro y en verde. None si no hay patrón."""
    hoy = t // DIA
    d = {n: [x for x in v1h if x["t"] // DIA == hoy - n] for n in (1, 2)}
    if len(d[1]) < 24 or len(d[2]) < 24:
        return None
    ayer, antes = d[1], d[2]
    o, c = ayer[0]["o"], ayer[-1]["c"]
    hi, lo = max(x["h"] for x in ayer), min(x["l"] for x in ayer)
    hi2, lo2 = max(x["h"] for x in antes), min(x["l"] for x in antes)
    corto = hi > hi2 and c < hi2 and c < o
    largo = lo < lo2 and c > lo2 and c > o
    if corto == largo:  # ninguno, o barrió ambos lados
        return None
    return {"lado": -1 if corto else 1, "max": hi, "min": lo}


def señal(v, previo, tick):
    """Evalúa la última vela de 5m cerrada. `v` debe incluir todo el día actual."""
    if len(v) < 100:
        return None
    lado, x, p = previo["lado"], v[-1], v[-2]
    dia = x["t"] // DIA * DIA
    inicio = apertura_londres(x["t"])
    hoy = [y for y in v if y["t"] >= dia]
    asia = [y for y in hoy if y["t"] < dia + 7 * HORA]
    antes = [y for y in hoy if y["t"] < inicio]
    londres = [y for y in hoy if y["t"] >= inicio]
    hora1 = [y for y in londres if y["t"] < inicio + HORA]
    if not asia or not hora1:
        return None

    # Para cortos se trabaja con máximos; para largos, con mínimos
    clave, peor = ("h", max) if lado == -1 else ("l", min)
    niveles = {"máximo de Asia": peor(y[clave] for y in asia),
               "máximo/mínimo del día": peor(y[clave] for y in antes),
               "máximo del día anterior" if lado == -1 else "mínimo del día anterior":
                   previo["max"] if lado == -1 else previo["min"]}
    barrida = peor(y[clave] for y in hora1)
    # Falsa ruptura: superó el nivel en la 1ª hora y ahora cierra otra vez dentro
    tomados = [n for n, nivel in niveles.items()
               if (barrida - nivel) * -lado > 0 and (x["c"] - nivel) * lado > 0]
    if not tomados:
        return None
    extremo = peor(y[clave] for y in londres)

    # Vela envolvente en una de las últimas 3 velas
    def envolvente(a, b):
        return ((a["c"] - a["o"]) * lado < 0 and (b["c"] - b["o"]) * lado > 0
                and (b["c"] - a["o"]) * lado > 0 and (b["o"] - a["c"]) * lado <= a["c"] * 0.0005)

    if not any(envolvente(v[-i - 1], v[-i]) for i in (1, 2, 3)):
        return None

    # Ruptura de estructura: primer cierre más allá del último pivote previo al extremo
    i_ext = next(i for i in range(len(v) - 1, -1, -1) if v[i][clave] == extremo)
    otro = "l" if lado == -1 else "h"
    pivote = None
    for i in range(i_ext - 2, max(i_ext - 60, 2), -1):
        vecinos = [v[j][otro] for j in range(i - 2, i + 3)]
        if v[i][otro] == (min if lado == -1 else max)(vecinos):
            pivote = v[i][otro]
            break
    if pivote is None or (x["c"] - pivote) * lado <= 0 or (p["c"] - pivote) * lado > 0:
        return None

    entrada = x["c"]
    stop = extremo - lado * config.STOP_BUF * atr(v)[-1]
    minimo = entrada * (1 - lado * config.MIN_STOP_PCT / 100)
    stop = min(stop, minimo) if lado == 1 else max(stop, minimo)
    r = (entrada - stop) * lado
    if r <= 0 or r > entrada * config.MAX_STOP_PCT / 100:
        return None
    objetivo = max(y["h"] for y in hoy) if lado == 1 else min(y["l"] for y in hoy)
    tp1 = objetivo if (objetivo - entrada) * lado >= 0.5 * r else entrada + lado * r
    nivel = previo["max"] if lado == 1 else previo["min"]
    tp2 = nivel if (nivel - tp1) * lado > 0 else entrada + lado * max(2.0, config.MIN_RR) * r
    if (tp2 - entrada) * lado < config.MIN_RR * r:
        return None
    return {"lado": lado, "entrada": entrada, "stop": stop, "tp1": tp1, "tp2": tp2, "r": r,
            "t": x["t"], "mercado": True, "nivel": ", ".join(tomados)}
