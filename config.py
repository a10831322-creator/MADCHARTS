"""Ajustes. Todos se pueden cambiar con variables de entorno (valores del script v4)."""
import os


def _s(nombre, defecto=""):
    """Sin los espacios, saltos de línea ni comillas que se cuelan al copiar y pegar."""
    return os.getenv(nombre, defecto).strip().strip("\"'").strip()


def _n(nombre, defecto):
    return float(_s(nombre, defecto) or defecto)


def _b(nombre, defecto):
    return _s(nombre, defecto) == "1"


TOKEN = _s("TELEGRAM_BOT_TOKEN")
CHAT_ID = _s("TELEGRAM_CHAT_ID")
RUTA_ESTADO = _s("RUTA_ESTADO") or "estado.json"

# Patrón en 15m
BRK_LEN = int(_n("BRK_LEN", "20"))
MAX_WAIT = int(_n("MAX_WAIT", "24"))
TOUCH_BARS = int(_n("TOUCH_BARS", "4"))
TOUCH_TOL = _n("TOUCH_TOL", "0.25")
MAX_IMPULSE = _n("MAX_IMPULSE", "4.0")
WAIT_CONF = int(_n("WAIT_CONF", "2"))  # velas de 15m para esperar la confirmación 5m
MIN_RR = _n("MIN_RR", "1.5")
STOP_BUF = _n("STOP_BUF", "0.2")
MIN_STOP_PCT = _n("MIN_STOP_PCT", "0.6")
MAX_STOP_PCT = _n("MAX_STOP_PCT", "3.0")
USE_BTC = _b("USE_BTC", "1")
USE_H1 = _b("USE_H1", "1")
NO_WEEKEND = _b("NO_WEEKEND", "0")

# Semana, sesgo y caja
USE_WEEK = _b("USE_WEEK", "1")
USE_BIAS = _b("USE_BIAS", "1")
USE_BOX = _b("USE_BOX", "1")
USE_INVAL = _b("USE_INVAL", "1")
BIAS_LEN = int(_n("BIAS_LEN", "2"))

# Estrategias activas
BASELINE = _b("BASELINE", "1")
FALSA_RUPTURA = _b("FALSA_RUPTURA", "1")
FBR_CONFIRMAR_MIN = int(_n("FBR_CONFIRMAR_MIN", "120"))
AVISAR_ESPERA = _b("AVISAR_ESPERA", "0")  # aviso "esperar confirmación"
EXPIRY = 3  # solo para órdenes pendientes guardadas por la versión anterior

# Gestión
BE_EN_R = _n("BE_EN_R", "1.0")        # breakeven al ganar 1R (0 = solo tras TP2)
COSTE_PCT = _n("COSTE_PCT", "0.2")    # comisión + deslizamiento, ida y vuelta
TRAILING_ATR = _n("TRAILING_ATR", "0")  # stop móvil tras TP2 (0 = desactivado)

# Tamaño sugerido
CAPITAL = _n("CAPITAL_USDT", "0")
RIESGO_PCT = _n("RIESGO_PCT", "0.5")  # % del capital que se pierde si salta el stop
MAX_APALANCAMIENTO = _n("MAX_APALANCAMIENTO", "3")

# Escaneo
VOLUMEN_MINIMO = _n("VOLUMEN_MINIMO_USDT", "0")  # 0 = todas
SOLO_CRIPTO = _b("SOLO_CRIPTO", "1")
MAX_SENALES = int(_n("MAX_SENALES", "10"))       # por vela
PETICIONES_POR_SEGUNDO = _n("PETICIONES_POR_SEGUNDO", "15")

# ---------- Ejecución en BingX ----------
MODO = (_s("MODO") or "demo").lower()             # senales | demo | real
CONFIRMO_REAL = _s("CONFIRMO_DINERO_REAL") == "SI"
API_KEY = _s("BINGX_API_KEY")
API_SECRET = _s("BINGX_API_SECRET")
APALANCAMIENTO = int(_n("APALANCAMIENTO", "3"))
MAX_POSICIONES = int(_n("MAX_POSICIONES", "3"))
MAX_PERDIDA_DIA_PCT = _n("MAX_PERDIDA_DIA_PCT", "3")
MAX_DESLIZAMIENTO_R = _n("MAX_DESLIZAMIENTO_R", "0.25")
PARCIALES = _b("PARCIALES", "0")                   # 0 = dejar correr el 100%
TRAILING_R = _n("TRAILING_R", "0")                 # tras breakeven, stop a X·R del mejor precio
PAUSA = _b("PAUSA", "0")                           # 1 = no abre operaciones nuevas
