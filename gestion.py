"""Seguimiento de cada señal vela a vela: entrada, TP1, TP2, breakeven y salida."""
import config
from estrategia import atr, ema

VELA = 300_000


def f(x):
    return f"{x:.8g}"


def nombre(op):
    return f"{op['simbolo']} {'LARGO' if op['lado'] == 1 else 'CORTO'}"


def nueva(simbolo, s):
    op = {**s, "simbolo": simbolo, "estado": "pendiente", "ultima": s["t"], "velas": 0,
            "resto": 1.0, "ganado": 0.0, "be": False, "tp1_ok": False, "tp2_ok": False,
            "h1": False, "extremo": s["entrada"]}
    if s.get("mercado"):  # entrada al cierre de la confirmación
        op.update(estado="abierta", precio=s["entrada"])
    return op


def _cerrar(op, precio, motivo, avisos):
    op["ganado"] += op["resto"] * (precio - op["precio"]) * op["lado"] / op["r"]
    neto = op["ganado"] - op["precio"] * config.COSTE_PCT / 100 / op["r"]
    icono = "✅" if neto > 0.05 else ("➖" if neto > -0.05 else "❌")
    avisos.append(f"{icono} {nombre(op)} CERRADA ({motivo}) en {f(precio)}\n"
                  f"Resultado estimado: {neto:+.2f}R")
    op["estado"] = "cerrada"


def _proteger(op, avisos):
    """Stop a la entrada más los costes, para no perder."""
    if op["be"]:
        return
    nivel = op["precio"] * (1 + op["lado"] * config.COSTE_PCT / 100)
    op["be"] = True
    if (nivel - op["stop"]) * op["lado"] > 0:
        op["stop"] = nivel
        avisos.append(f"🛡️ {nombre(op)}: MUEVE EL STOP A BREAKEVEN → {f(nivel)}")


def avanzar(op, v, h1_ema=None):
    """Procesa las velas de 5m posteriores a la última vista. Devuelve los avisos."""
    avisos, lado = [], op["lado"]
    c = [x["c"] for x in v]
    e50, a = ema(c, 50), atr(v)
    for i in range(1, len(v)):
        x, p = v[i], v[i - 1]
        if x["t"] <= op["ultima"] or op["estado"] == "cerrada":
            continue
        op["ultima"] = x["t"]
        favor, contra = (x["h"], x["l"]) if lado == 1 else (x["l"], x["h"])

        if op["estado"] == "pendiente":
            op["velas"] += 1
            if (favor - op["entrada"]) * lado >= 0:
                op["estado"] = "abierta"
                op["precio"] = max(x["o"], op["entrada"]) if lado == 1 else min(x["o"], op["entrada"])
                avisos.append(f"▶️ {nombre(op)} ACTIVADA en {f(op['precio'])}\nStop: {f(op['stop'])}")
                # Prudencia: si la misma vela toca el stop, se da por perdida
                if (contra - op["stop"]) * lado <= 0:
                    _cerrar(op, op["stop"], "stop", avisos)
                    continue
            else:
                sma = sum(c[max(0, i - 49):i + 1]) / len(c[max(0, i - 49):i + 1])
                roto = (x["c"] < min(e50[i], sma)) if lado == 1 else (x["c"] > max(e50[i], sma))
                if op["velas"] >= config.EXPIRY or roto:
                    avisos.append(f"🚫 {nombre(op)}: señal anulada, cancela la orden")
                    op["estado"] = "cerrada"
                continue
        elif (contra - op["stop"]) * lado <= 0:
            # Si la vela abre ya más allá del stop, se sale a la apertura
            salida = min(x["o"], op["stop"]) if lado == 1 else max(x["o"], op["stop"])
            _cerrar(op, salida, "breakeven/stop protegido" if op["be"] else "stop", avisos)
            continue

        for clave, texto in (("tp1", "TP1"), ("tp2", "TP2")):
            if not op[clave + "_ok"] and (favor - op[clave]) * lado >= 0:
                op[clave + "_ok"] = True
                op["ganado"] += 0.25 * (op[clave] - op["precio"]) * lado / op["r"]
                op["resto"] -= 0.25
                avisos.append(f"🎯 {nombre(op)}: {texto} en {f(op[clave])} → cierra el 25%")

        op["extremo"] = max(op["extremo"], favor) if lado == 1 else min(op["extremo"], favor)
        ganancia_r = (op["extremo"] - op["precio"]) * lado / op["r"]
        if op["tp2_ok"] or (config.BE_EN_R > 0 and ganancia_r >= config.BE_EN_R):
            _proteger(op, avisos)

        if op["tp2_ok"] and config.TRAILING_ATR > 0:
            movil = op["extremo"] - lado * config.TRAILING_ATR * a[i]
            # Solo avisa si mejora al menos 0,25R, para no llenar el chat
            if (movil - op["stop"]) * lado >= 0.25 * op["r"]:
                op["stop"] = movil
                avisos.append(f"📈 {nombre(op)}: sube la protección, stop → {f(movil)}")

        # Salida del resto: prueba de la EMA50 de 1H + ruptura contraria
        if op["tp1_ok"] and h1_ema and x["l"] <= h1_ema <= x["h"]:
            op["h1"] = True
        if op["h1"]:
            giro = (p["c"] - p["o"]) * lado < 0
            rompe = x["c"] < p["l"] if lado == 1 else x["c"] > p["h"]
            if giro and rompe:
                _cerrar(op, x["c"], "salida H1", avisos)
    return avisos
