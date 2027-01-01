import logging
import time

import requests

import config


def enviar(texto):
    """True si se envió. No registra URLs: contienen el token."""
    if not config.TOKEN or not config.CHAT_ID:
        logging.warning("Telegram sin configurar:\n%s", texto)
        return True
    for _ in range(3):
        try:
            r = requests.post(f"https://api.telegram.org/bot{config.TOKEN}/sendMessage",
                              json={"chat_id": config.CHAT_ID, "text": texto[:4000]}, timeout=15)
            if r.ok:
                return True
            logging.error("Telegram %s: %s", r.status_code, r.text)
            espera = r.json().get("parameters", {}).get("retry_after", 3)
        except (requests.RequestException, ValueError) as e:
            logging.error("Error con Telegram: %s", type(e).__name__)
            espera = 3
        time.sleep(espera)
    return False
