"""Abre y vigila posiciones reales. Regla principal: nunca una posición sin stop en BingX."""
import logging
import math
import os
import threading
import time

import broker
import config
import gestion
import telegram

candado = threading.RLock()
_fallos = {}  # errores seguidos al vigilar


def activo():
    return config.MODO in ("demo", "real")


def comprobar():
    """Falla al arrancar si la configuración no es segura."""
    if config.MODO not in ("senales", "demo", "real"):
        raise SystemExit("MODO debe ser senales, demo o real")
    if not activo():
        return
    if not config.API_KEY or not config.API_SECRET:
        raise SystemExit("Faltan BINGX_API_KEY y BINGX_API_SECRET (o usa MODO=senales)")
    if config.MODO == "real" and not config.CONFIRMO_REAL:
        raise SystemExit("Para dinero real añade CONFIRMO_DINERO_REAL=SI")


def avisar(estado, texto):
    estado["cola"].append(("💵 REAL | " if config.MODO == "real" else "🧪 DEMO | ") + texto)


def preparar_estado(estado):
    """Lo anotado en demo no vale en real (ni al revés): se guarda aparte por modo."""
    anterior = estado.get("modo")
    if anterior is None:  # estado de la versión antigua: ante la duda, era demo
        anterior = "demo" if config.MODO == "real" else config.MODO
    estado["modo"] = config.MODO
    if anterior == config.MODO:
        return
    aparte = estado.setdefault("por_modo", {})
    aparte[anterior] = estado.get("reales", {})
    estado["reales"] = aparte.pop(config.MODO, {})
    estado.pop("dia", None)  # el capital inicial del día era de la otra cuenta
    if aparte[anterior]:
        avisar(estado, f"Cambio de modo {anterior} → {config.MODO}. Dejo de gestionar en {anterior}: "
                       f"{', '.join(aparte[anterior])} (revísalas en BingX).")


def marcar_dia(estado):
    """Anota el capital al empezar el día UTC; la pérdida diaria se mide desde ahí."""
    dia = int(time.time() // 86400)
    d = estado.get("dia", {})
    if d.get("dia") == dia and d.get("inicio", 0) > 0:
        return
    equity = broker.equity()
    if equity <= 0:
        return  # cuenta aún sin fondos: medir desde 0 anularía el límite
    with candado:
        estado["dia"] = {"dia": dia, "inicio": equity, "avisado": False}


def _params(op, cierre):
    """side/positionSide según el modo de la cuenta (cobertura o unidireccional)."""
    d = op["lado"]
    p = {"symbol": op["simbolo"], "side": "BUY" if (d == 1) != cierre else "SELL"}
    if op["cobertura"]:
        p["positionSide"] = "LONG" if d == 1 else "SHORT"
    else:
        p["positionSide"] = "BOTH"
        if cierre:
            p["reduceOnly"] = "true"
    return p


def cerrar_mercado(op, cantidad):
    broker.orden(**_params(op, True), type="MARKET", quantity=cantidad)


def _poner_stop(op, precio, cantidad):
    d = broker.orden(**_params(op, True), type="STOP_MARKET", quantity=cantidad,
                     stopPrice=precio, workingType="MARK_PRICE")
    return str(d.get("order", d).get("orderId"))


def mover_stop(estado, op, precio, cantidad):
    """Pone el nuevo y cancela los antiguos. False si no se movió (o hubo que cerrar)."""
    precio = round(precio, op["dec_precio"])
    viejos = [str(o["orderId"]) for o in broker.stops(op["simbolo"], op["lado"])]
    try:
        _poner_stop(op, precio, cantidad)
    except broker.ErrorBingX as e:
        if viejos and isinstance(e, broker.ErrorRed):
            raise  # fallo pasajero: se conserva el stop que ya protege y se reintenta luego
        logging.warning("%s: no admite un segundo stop: %s", op["simbolo"], e)
        for i in viejos:
            broker.cancelar(op["simbolo"], i)
        habia, viejos = bool(viejos), []
        try:
            _poner_stop(op, precio, cantidad)
        except broker.ErrorBingX as e2:
            if habia:
                try:
                    _poner_stop(op, op["stop"], cantidad)  # recuperar el nivel anterior
                    if not op.get("aviso_stop"):  # una sola vez, no cada 10 s
                        avisar(estado, f"⚠️ {gestion.nombre(op)}: BingX rechaza el stop nuevo en "
                                       f"{gestion.f(precio)}. Sigue el anterior en {gestion.f(op['stop'])}. {e2}")
                        op["aviso_stop"] = True
                    return False
                except broker.ErrorBingX as e3:
                    logging.error("%s: tampoco vuelve el stop anterior: %s", op["simbolo"], e3)
            cerrar_mercado(op, cantidad)
            avisar(estado, f"⚠️ {gestion.nombre(op)}: no se pudo poner el stop. Posición cerrada. {e2}")
            return False
    for i in viejos:
        try:
            broker.cancelar(op["simbolo"], i)
        except broker.ErrorBingX as e:
            logging.warning("No se canceló el stop antiguo: %s", e)
    op["stop"] = precio
    op.pop("aviso_stop", None)
    return True


def _asegurar_stop(estado, op, cantidad):
    """False si no se pudo poner y hubo que cerrar."""
    if broker.stops(op["simbolo"], op["lado"]):
        return True
    return mover_stop(estado, op, op["stop"], cantidad)


def _limite_diario(estado, equity):
    dia = int(time.time() // 86400)
    d = estado.get("dia")
    if not d or d["dia"] != dia or d["inicio"] <= 0:
        d = estado["dia"] = {"dia": dia, "inicio": equity, "avisado": False}
    if equity > d["inicio"] * (1 - config.MAX_PERDIDA_DIA_PCT / 100):
        return False
    if not d["avisado"]:
        avisar(estado, f"🛑 Límite de pérdida diaria ({config.MAX_PERDIDA_DIA_PCT}%). No abro más hoy (UTC).")
        d["avisado"] = True
    return True


def abrir(estado, senal, guardar):
    s, d = senal["simbolo"], senal["lado"]
    with candado:
        reales = estado.setdefault("reales", {})
        if config.PAUSA or s in reales:
            return
        if len(reales) >= config.MAX_POSICIONES:
            avisar(estado, f"{s}: no abierta, ya hay {len(reales)} posiciones")
            return
        try:
            equity = broker.equity()
            if _limite_diario(estado, equity):
                return
            if s in broker.posiciones():
                avisar(estado, f"{s}: ya tienes una posición en esta moneda; no la toco")
                return
            c = broker.contrato(s)
            marca = broker.precio_marca(s)
            r = senal["r"]
            if abs(marca - senal["entrada"]) > config.MAX_DESLIZAMIENTO_R * r or (marca - senal["stop"]) * d <= 0:
                avisar(estado, f"{s}: no abierta, el precio se ha movido demasiado")
                return
            # Cantidad: si salta el stop se pierde RIESGO_PCT (incluidos costes)
            perdida_unidad = abs(marca - senal["stop"]) + marca * config.COSTE_PCT / 100
            cantidad = equity * config.RIESGO_PCT / 100 / perdida_unidad
            tope = equity * config.APALANCAMIENTO * 0.9 / config.MAX_POSICIONES / marca
            factor = 10 ** c["dec_cant"]
            cantidad = math.floor(min(cantidad, tope) * factor) / factor
            if cantidad <= 0 or cantidad < c["min_cant"] or cantidad * marca < c["min_usdt"]:
                avisar(estado, f"{s}: no abierta, el tamaño queda por debajo del mínimo de BingX")
                return
            op = {**senal, "cobertura": broker.cobertura(), "dec_precio": c["dec_precio"],
                  "dec_cant": c["dec_cant"], "stop": round(senal["stop"], c["dec_precio"]),
                  "estado": "enviando", "enviada": time.time()}
            broker.ajustar_cuenta(s, ("LONG" if d == 1 else "SHORT") if op["cobertura"] else "BOTH")
        except Exception as e:  # cualquier respuesta rara: no abrir y seguir con el resto
            logging.warning("%s: no abierta: %r", s, e)
            avisar(estado, f"{s}: no abierta. {e}")
            return

        reales[s] = op
        guardar(estado)  # se anota ANTES de enviar, por si el bot se reinicia
        try:
            stop_json = ('{"type":"STOP_MARKET","stopPrice":%s,"workingType":"MARK_PRICE"}'
                         % broker.texto(op["stop"]))
            broker.orden(**_params(op, False), type="MARKET", quantity=cantidad,
                         stopLoss=stop_json,
                         clientOrderId=f"mc{s.replace('-', '').lower()}{senal['t']}"[:40])
        except broker.ErrorBingX as e:
            # Puede haberse ejecutado igualmente: vigilar() lo comprueba en BingX
            avisar(estado, f"⚠️ {s}: respuesta dudosa al abrir, lo compruebo. {e}")
        guardar(estado)


def _vigilar_una(estado, s, op, abiertas):
    validos = (op["lado"],) if op["cobertura"] else (op["lado"], 0)
    pos = next((p for p in abiertas.get(s, []) if p["lado"] in validos), None)
    if pos is None:
        if op["estado"] == "enviando" and time.time() - op["enviada"] < 60:
            return
        # Una sola respuesta vacía de BingX no basta para retirar el stop
        op["ausencias"] = op.get("ausencias", 0) + 1
        if op["ausencias"] < 3:
            return
        for o in broker.stops(s, op["lado"]):
            broker.cancelar(s, str(o["orderId"]))
        del estado["reales"][s]
        if op["estado"] == "abierta":
            avisar(estado, f"🏁 {gestion.nombre(op)} CERRADA. Revisa el resultado en BingX.")
        else:
            avisar(estado, f"{gestion.nombre(op)}: no encuentro la posición (no se abrió o se cerró "
                           "al instante). Revísalo en BingX.")
        return
    op["ausencias"] = 0

    cantidad, d = pos["cantidad"], op["lado"]
    if op["estado"] == "enviando":
        op.update(estado="abierta", precio=pos["precio"], mejor=pos["precio"], be=False,
                  r=abs(pos["precio"] - op["stop"]) or op["r"], h1=False, tocado=False)
        if not _asegurar_stop(estado, op, cantidad):
            return
        avisar(estado, f"▶️ {gestion.nombre(op)} ABIERTA {cantidad} a {gestion.f(pos['precio'])}\n"
                       f"Stop en BingX: {gestion.f(op['stop'])}")
        return

    marca = broker.precio_marca(s)
    if (marca - op["stop"]) * d <= 0:
        cerrar_mercado(op, cantidad)  # el stop debió saltar y la posición sigue abierta
        return
    if not _asegurar_stop(estado, op, cantidad):
        return
    op["mejor"] = max(op["mejor"], marca) if d == 1 else min(op["mejor"], marca)
    if (op["mejor"] - op["tp1"]) * d >= 0:
        op["tocado"] = True

    # Primero se protege: un parcial que falle no puede dejar el stop sin mover
    _proteger(estado, op, marca, cantidad)
    if config.PARCIALES:
        _parciales(estado, op, marca, cantidad)


def _proteger(estado, op, marca, cantidad):
    """Al ganar BE_EN_R: stop a la entrada + comisiones y la operación sigue abierta."""
    d = op["lado"]
    ganado_r = (op["mejor"] - op["precio"]) * d / op["r"]
    if not op["be"] and config.BE_EN_R > 0 and ganado_r >= config.BE_EN_R:
        nivel = op["precio"] * (1 + d * config.COSTE_PCT / 100)
        if (marca - nivel) * d > 0 and mover_stop(estado, op, nivel, cantidad):
            op["be"] = True
            avisar(estado, f"🛡️ {gestion.nombre(op)}: stop movido a BREAKEVEN {gestion.f(op['stop'])}. Dejo correr.")
    elif op["be"] and config.TRAILING_R > 0:
        nivel = op["mejor"] - d * config.TRAILING_R * op["r"]
        if (nivel - op["stop"]) * d >= 0.25 * op["r"] and (marca - nivel) * d > 0:
            if mover_stop(estado, op, nivel, cantidad):
                avisar(estado, f"📈 {gestion.nombre(op)}: stop sube a {gestion.f(op['stop'])}")


def _parciales(estado, op, marca, cantidad):
    d = op["lado"]
    for clave in ("tp1", "tp2"):
        if not op.get(clave + "_ok") and (marca - op[clave]) * d >= 0:
            factor = 10 ** op["dec_cant"]
            parte = math.floor(op.setdefault("inicial", cantidad) * 0.25 * factor) / factor
            if parte > 0:
                cerrar_mercado(op, parte)
                avisar(estado, f"🎯 {gestion.nombre(op)}: cerrado 25% en {clave.upper()}")
            op[clave + "_ok"] = True
            return


def _fallo(estado, clave, error):
    """Avisa por Telegram si no se puede vigilar (a ~1 min y luego cada ~1 h)."""
    n = _fallos[clave] = _fallos.get(clave, 0) + 1
    logging.error("Vigilando %s: %s", clave, error)
    if n == 6 or n % 360 == 0:
        avisar(estado, f"⚠️ No consigo vigilar {clave}: {error}. Comprueba en BingX que tiene stop.")


def vigilar(estado):
    with candado:
        if not estado.get("reales"):
            return
        try:
            abiertas = broker.posiciones()  # si falla, no se asume nada
        except Exception as e:
            _fallo(estado, "la cuenta", e)
            return
        _fallos.pop("la cuenta", None)
        for s, op in list(estado["reales"].items()):
            try:
                _vigilar_una(estado, s, op, abiertas)
                _fallos.pop(s, None)
            except Exception as e:
                _fallo(estado, s, e)


def salida_h1(estado, s, v5, ema_h1):
    """Igual que el script: tras tocar TP1 y probar la EMA50 de 1H, sale en el giro contrario."""
    with candado:
        op = estado.get("reales", {}).get(s)
        if not op or op["estado"] != "abierta" or not op.get("tocado"):
            return
        x, p, d = v5[-1], v5[-2], op["lado"]
        if x["l"] <= ema_h1 <= x["h"]:
            op["h1"] = True
        rompe = x["c"] < p["l"] if d == 1 else x["c"] > p["h"]
        if op["h1"] and (p["c"] - p["o"]) * d < 0 and rompe:
            validos = (d,) if op["cobertura"] else (d, 0)
            for pos in broker.posiciones().get(s, []):
                if pos["lado"] in validos:
                    cerrar_mercado(op, pos["cantidad"])
                    avisar(estado, f"{gestion.nombre(op)}: salida H1 a mercado")


def _comprobar_volumen(estado):
    """En Railway, sin el estado en el Volume se olvidan las posiciones al redesplegar."""
    if not os.getenv("RAILWAY_PROJECT_ID"):
        return
    volumen = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").rstrip("/")
    if volumen and os.path.abspath(config.RUTA_ESTADO).startswith(volumen + "/"):
        return
    msg = (f"El estado no está en un Volume. Monta uno en /data y pon "
           f"RUTA_ESTADO={volumen or '/data'}/estado.json")
    if config.MODO == "real":
        telegram.enviar(f"❌ {msg}")
        logging.error(msg)
        time.sleep(60)
        raise SystemExit(1)
    avisar(estado, f"⚠️ {msg}")


def arranque(estado):
    _comprobar_volumen(estado)
    while True:
        try:
            capital = broker.equity()
            break
        except broker.ErrorRed as e:  # BingX no responde: esperar, no caerse
            logging.error("Arranque, reintento en 30 s: %s", e)
            time.sleep(30)
        except broker.ErrorBingX as e:
            msg = f"❌ No puedo entrar en tu cuenta de BingX: {e}"
            if " 100001 " in str(e):
                msg += ("\nLa firma no coincide: BINGX_API_SECRET no corresponde a BINGX_API_KEY. "
                        "Crea una clave nueva y copia las dos en Railway.\n" + broker.diagnostico())
            telegram.enviar(msg)
            logging.error(msg)
            time.sleep(60)  # para no reiniciar en bucle cada segundo
            raise SystemExit(1)
    avisar(estado, f"Capital: {capital:.2f} | riesgo {config.RIESGO_PCT}% | "
                   f"máx {config.MAX_POSICIONES} posiciones | x{config.APALANCAMIENTO}")
    if capital <= 0:
        avisar(estado, "⚠️ Saldo 0 en futuros perpetuos: transfiere fondos a esa cuenta en BingX.")
    try:
        abiertas = broker.posiciones()
    except broker.ErrorBingX as e:
        logging.error("Posiciones al arrancar: %s", e)
        abiertas = {}
    ajenas = [s for s in abiertas if s not in estado.get("reales", {})]
    if ajenas:
        avisar(estado, "⚠️ Posiciones que el bot NO gestiona: " + ", ".join(ajenas))
