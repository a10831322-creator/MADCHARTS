"""Niveles diarios/semanales (UTC) y sesgo por ruptura falsa, igual que el script v4."""
import config

DIA = 86_400_000


def semana(t):
    return (t // DIA + 3) // 7  # semanas de lunes a domingo


def _agrupar(velas, clave):
    g = {}
    for x in velas:
        g.setdefault(clave(x["t"]), []).append(x)
    return g


def _resumen(v):
    return {"h": max(x["h"] for x in v), "l": min(x["l"] for x in v), "c": v[-1]["c"]}


def calcular(v1h, v15, ahora):
    """`ahora` es la apertura de la última vela de 15m cerrada. None si falta historial."""
    hoy = ahora // DIA
    dias = _agrupar([x for x in v1h if x["t"] // DIA < hoy], lambda t: t // DIA)
    if hoy - 1 not in dias or hoy - 2 not in dias:
        return None
    resumen = {d: _resumen(v) for d, v in dias.items()}
    semanas = {s: _resumen(v) for s, v in
               _agrupar([x for x in v1h if x["t"] // DIA < hoy], semana).items()}
    sesgo, quedan, tope, origen = 0, 0, None, ""
    for d in sorted(resumen)[1:]:
        if d - 1 not in resumen:
            continue
        y, antes = resumen[d], resumen[d - 1]
        s = (d + 3) // 7
        ds = y["h"] > antes["h"] and y["c"] < antes["h"]
        dl = y["l"] < antes["l"] and y["c"] > antes["l"]
        ws = wl = cs = cl = False
        prev = semanas.get(s - 1)
        fin_semana = (d + 1 + 3) // 7 != s
        if config.USE_WEEK and prev:
            ws = y["h"] > prev["h"] and y["c"] < prev["h"]
            wl = y["l"] < prev["l"] and y["c"] > prev["l"]
            if fin_semana:
                cs = semanas[s]["h"] > prev["h"] and y["c"] < prev["h"]
                cl = semanas[s]["l"] < prev["l"] and y["c"] > prev["l"]
        corto, largo = ds or ws or cs, dl or wl or cl
        if corto != largo:
            sesgo, quedan = (1 if largo else -1), config.BIAS_LEN
            if largo:
                tope = semanas[s]["l"] if cl else y["l"]
            else:
                tope = semanas[s]["h"] if cs else y["h"]
            origen = "semanal" if (wl or cl if largo else ws or cs) else "diaria"
        else:
            quedan = max(quedan - 1, 0)
            if quedan == 0 or corto:
                sesgo = quedan = 0
        # Invalidación durante el día siguiente
        sig = d + 1
        velas = [x for x in v15 if x["t"] // DIA == hoy] if sig == hoy else dias.get(sig, [])
        if config.USE_INVAL and sesgo and any((x["c"] - tope) * sesgo < 0 for x in velas):
            sesgo = quedan = 0
    prev = semanas.get(semana(ahora) - 1) if config.USE_WEEK else None
    return {"pdh": resumen[hoy - 1]["h"], "pdl": resumen[hoy - 1]["l"],
            "pwh": prev["h"] if prev else None, "pwl": prev["l"] if prev else None,
            "sesgo": sesgo, "invalida": tope if sesgo else None, "origen": origen if sesgo else ""}
