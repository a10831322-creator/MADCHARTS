"""Sigue las señales cada 5 minutos y escanea todas las monedas cada 15."""
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import bingx
import config
import contexto
import estrategia
import gestion
import telegram
import trader

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
VELA = 300_000


def cargar():
    try:
        with open(config.RUTA_ESTADO) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {"ops": {}, "cola": []}


def guardar(estado):
    with trader.candado:
        tmp = config.RUTA_ESTADO + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(estado, fh)
        os.replace(tmp, config.RUTA_ESTADO)


def vaciar_cola(estado):
    while estado["cola"] and telegram.enviar(estado["cola"][0]):
        estado["cola"].pop(0)
        guardar(estado)


def seguir(estado, corte):
    for s, op in list(estado["ops"].items()):
        try:
            v = bingx.velas(s, "5m", 500, corte)
            h1 = [x["c"] for x in bingx.velas(s, "1h", 300, corte)]
            estado["cola"] += gestion.avanzar(op, v, estrategia.ema(h1, 50)[-1])
            if op["estado"] == "cerrada":
                del estado["ops"][s]
        except Exception:
            logging.exception("No se pudo seguir %s", s)


def _par(n):
    return f"{gestion.f(n[0])} / {gestion.f(n[1])}" if n else "-"


def mensaje(op, ctx, sesion):
    d, r, e = op["lado"], op["r"], op["entrada"]
    sesgo = {1: "ALCISTA", -1: "BAJISTA", 0: "sin sesgo"}[ctx["sesgo"]]
    if ctx["sesgo"]:
        sesgo += f" ({ctx['origen']})"
    caja = "sin datos"
    if ctx["pwh"] is not None:
        caja = ("expansión alcista" if e > ctx["pwh"] else
                "expansión bajista" if e < ctx["pwl"] else "dentro de la caja")
    parte = "" if trader.activo() and not config.PARCIALES else " (25%)"
    t = [f"{'🟢 ENTRAR COMPRA' if d == 1 else '🔴 ENTRAR VENTA'} {op['simbolo']}",
         f"{op['tipo']} | 15m + confirmación 5m ✅",
         f"Entrada a mercado: {gestion.f(e)}",
         f"Stop: {gestion.f(op['stop'])} ({r / e * 100:.2f}%)",
         f"TP1{parte}: {gestion.f(op['tp1'])}",
         f"TP2{parte}: {gestion.f(op['tp2'])} | {abs(op['tp2'] - e) / r:.1f}R",
         "Resto (50%): dejar correr" if parte else "El bot deja correr el 100%"]
    if config.BE_EN_R > 0:
        t.append(f"Breakeven al llegar a: {gestion.f(e + d * config.BE_EN_R * r)}")
    if config.CAPITAL > 0:
        nocional = min(config.CAPITAL * config.RIESGO_PCT / 100 * e / r,
                       config.CAPITAL * config.MAX_APALANCAMIENTO)
        t.append(f"Tamaño sugerido: {nocional:.0f} USDT")
    if op.get("barrida"):
        t.append(f"Barrió: {op['barrida']}")
    t += ["", f"Sesgo: {sesgo}", f"Semana: {caja}"]
    if ctx["sesgo"] == d:
        t.append(f"Idea inválida si cierra {'bajo' if d == 1 else 'sobre'} {gestion.f(ctx['invalida'])}")
    t += ["", "Máx / mín",
          f"Hoy: {_par(sesion['hoy'])}",
          f"Asia: {_par(sesion['asia'])}",
          f"Londres: {_par(sesion['londres'])}",
          f"Día anterior: {_par((ctx['pdh'], ctx['pdl']))}"]
    if ctx["pwh"] is not None:
        t.append(f"Semana anterior: {_par((ctx['pwh'], ctx['pwl']))}")
    return "\n".join(t)


def evaluar(s, corte, btc, usadas):
    """Revisa una moneda al cierre de una vela de 15m. Devuelve (señal, ctx, sesión, espera)."""
    v15 = bingx.velas(s, "15m", 500, corte)
    if not v15 or v15[-1]["t"] != corte - estrategia.M15:
        return None
    t = v15[-1]["t"]
    if estrategia.fin_de_semana(t):
        return None
    pats = estrategia.patrones(v15) if config.BASELINE else []
    mirar_fbr = (config.FALSA_RUPTURA and estrategia.en_londres(t)
                 and usadas.get(s + "|rf") != t // estrategia.DIA)
    if not pats and not mirar_fbr:
        return None
    v1h = bingx.velas(s, "1h", 1000, corte)
    ctx = contexto.calcular(v1h, v15, t)
    if ctx is None:
        return None
    v5 = bingx.velas(s, "5m", 300, corte)
    if len(v5) < 100:
        return None
    senal, espera = None, None
    if mirar_fbr:
        senal = estrategia.ruptura_falsa(v15, v5, ctx)
    for d, j in pats:
        if senal:
            break
        if usadas.get(f"{s}|{d}") == v15[j]["t"]:
            continue
        senal, falta = estrategia.baseline(v15, v5, v1h, ctx, d, j, btc)
        if falta:
            espera = (d, v15[j]["t"])
    if not senal and not espera:
        return None
    return senal, ctx, estrategia.niveles_sesion(v15), espera


def escanear(estado, corte, simbolos):
    usadas = estado.setdefault("usadas", {})
    btc = estrategia.tendencia_btc(bingx.velas("BTC-USDT", "1h", 300, corte)) if config.USE_BTC else 0
    fallos = []

    def uno(s):
        try:
            res = evaluar(s, corte, btc, usadas)
            return res and (s, *res)
        except Exception as e:
            fallos.append(s)
            logging.warning("%s omitida: %s", s, e)

    with ThreadPoolExecutor(max_workers=8) as ex:
        halladas = [x for x in ex.map(uno, [s for s in simbolos
                                          if s not in estado["ops"] and s not in estado.get("reales", {})]) if x]
    senales = [x for x in halladas if x[1]]
    senales.sort(key=lambda x: -abs(x[1]["tp2"] - x[1]["entrada"]) / x[1]["r"])
    for s, senal, ctx, sesion, _ in senales[:config.MAX_SENALES]:
        # La entrada es al cierre: el seguimiento empieza en la siguiente vela de 5m
        senal.update(t=corte - VELA, mercado=True)
        op = gestion.nueva(s, senal)
        estado["cola"].append(mensaje(op, ctx, sesion))
        if trader.activo():
            trader.abrir(estado, op, guardar)
        else:
            estado["ops"][s] = op
        if senal["tipo"] == "BASELINE":
            usadas[f"{s}|{senal['lado']}"] = senal["patron"]
        else:
            usadas[s + "|rf"] = (corte - estrategia.M15) // estrategia.DIA
    if config.AVISAR_ESPERA:
        esperas = []
        for s, senal, _, _, espera in halladas:
            if not senal and usadas.get(f"{s}|e{espera[0]}") != espera[1]:
                usadas[f"{s}|e{espera[0]}"] = espera[1]
                esperas.append(f"{s} {'compra' if espera[0] == 1 else 'venta'}")
        if esperas:
            estado["cola"].append("⏳ ESPERAR confirmación 5m (aún no entrar):\n" + "\n".join(esperas))
    logging.info("Escaneo 15m: %d monedas, %d señales, %d fallos",
                 len(simbolos), len(senales), len(fallos))


def seguir_reales(estado, corte):
    for s in list(estado.get("reales", {})):
        try:
            v = bingx.velas(s, "5m", 100, corte)
            h1 = [x["c"] for x in bingx.velas(s, "1h", 300, corte)]
            trader.salida_h1(estado, s, v, estrategia.ema(h1, 50)[-1])
        except Exception as e:
            logging.error("Salida H1 %s: %s", s, e)


def vigilante(estado):
    """Hilo aparte: revisa posiciones cada 10 s, también mientras se escanea."""
    while True:
        try:
            trader.vigilar(estado)
            guardar(estado)
        except Exception as e:
            logging.error("Vigilante: %s", e)
        time.sleep(10)


def main():
    trader.comprobar()
    estado = cargar()
    trader.preparar_estado(estado)
    guardar(estado)
    if trader.activo():
        trader.arranque(estado)
        threading.Thread(target=vigilante, args=(estado,), daemon=True).start()
    estado["cola"].append(f"🤖 Bot MadCharts 15m+5m v4 iniciado (modo {config.MODO}). Operaciones en seguimiento: {len(estado['ops'])}")
    ultimo = 0
    while True:
        try:
            vaciar_cola(estado)
            ahora = int(time.time() * 1000)
            corte = (ahora - 5000) // VELA * VELA  # 5 s de margen tras el cierre
            if corte > ultimo:
                if trader.activo():
                    try:
                        trader.marcar_dia(estado)
                    except Exception as e:
                        logging.error("Capital del día: %s", e)
                seguir(estado, corte)
                if trader.activo():
                    seguir_reales(estado, corte)
                guardar(estado)
                vaciar_cola(estado)
                if corte % estrategia.M15 == 0:
                    escanear(estado, corte, bingx.simbolos())
                    guardar(estado)
                ultimo = corte
        except Exception:
            logging.exception("Error en el ciclo; se reintentará")
            time.sleep(30)
        time.sleep(3)


if __name__ == "__main__":
    main()
