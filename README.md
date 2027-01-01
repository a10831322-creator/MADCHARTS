# Bot MadCharts 15m + 5m v3 (BingX → Telegram)

Lógica del script v4: patrón en 15m, confirmación en 5m.
**Puede abrir operaciones en tu cuenta de BingX.** Estrategia no probada con resultados reales: puedes perder dinero.

## Modos (`MODO`)
| Valor | Qué hace |
|---|---|
| `senales` | Solo Telegram |
| `demo` (por defecto) | Opera con saldo virtual VST |
| `real` | Dinero real; exige además `CONFIRMO_DINERO_REAL=SI` |

## Clave API
BingX → API Management. Activa solo lectura y **trading de futuros perpetuos**. **Nunca retiradas.** Guárdala solo en las variables de Railway.

## Cómo opera
- Entra a mercado con el stop ya puesto en BingX (margen aislado).
- A +1R mueve el stop a entrada + costes y deja correr el 100% (`PARCIALES=1` cierra 25% en TP1 y TP2).
- Sale por el stop o por la salida H1. `TRAILING_R=2` añade un stop que sigue al precio tras el breakeven.
- Límites: `RIESGO_PCT` 0.5, `MAX_POSICIONES` 3, `APALANCAMIENTO` 3, `MAX_PERDIDA_DIA_PCT` 3 (deja de abrir).
- `PAUSA=1` no abre más, pero sigue vigilando. Apagar el bot no cierra posiciones: queda el stop en BingX.
- No cierres ni cambies a mano las operaciones del bot, ni operes las mismas monedas.

## Avisos
🟢/🔴 entrar · ⏳ esperar (`AVISAR_ESPERA=1`) · 🛡️ breakeven · 🎯 TP1/TP2 · 📈 stop móvil · ✅/➖/❌ cierre

## Estrategias
- **Baseline:** ruptura, retroceso a la media de 50 y candle flip en 15m; estructura rota en 5m. Filtros de 1H y BTC.
- **Ruptura falsa:** a favor del sesgo, barrida en la 1ª hora de Londres y envolvente + ruptura en 5m.
- **Sesgo:** ruptura falsa diaria o semanal, dura `BIAS_LEN` días y se anula si el precio cierra más allá del extremo.
- **Caja:** no opera contra un cierre fuera de la semana anterior.
- Interruptores: `USE_WEEK`, `USE_BIAS`, `USE_BOX`, `USE_INVAL` (1 activo, 0 apagado).

## Gestión
- Al ganar `BE_EN_R` (1R) avisa para poner el stop en entrada + costes.
- 25% en TP1, 25% en TP2 y 50% corriendo hasta la salida por EMA50 de 1H o el stop.
- `TRAILING_ATR=4` activa además un stop móvil tras TP2.
- Breakeven no garantiza no perder: un salto de precio puede ejecutar peor que el stop.

## Actualizar
Sustituye los archivos en GitHub (borra `falsa_ruptura.py` si sigue). El Volume es obligatorio para operar.

## Instalar
1. Telegram: crea el bot con @BotFather, escríbele un mensaje y busca `chat.id` en `https://api.telegram.org/bot<TOKEN>/getUpdates`.
2. GitHub: sube el contenido de esta carpeta a un repositorio privado.
3. Railway: New Project → Deploy from GitHub repo.
4. Añade un **Volume** al servicio montado en `/data`.
5. Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `RUTA_ESTADO=/data/estado.json`.

Usa un token distinto del de tu otro bot si quieres separar los mensajes.

## Diferencias con TradingView
- El breakeven en 1R no está en el script original (allí va tras TP2). `BE_EN_R=0` lo deja como el original.
- Días y semanas en UTC. Las medias pueden diferir ligeramente por el historial usado.
- El bot entra al cierre de la vela de 15m; TradingView, en la apertura siguiente.
- El resultado en R es una estimación, no tu resultado real.

## Pruebas
`python -m unittest discover tests`

No es asesoramiento financiero.

## Error `100001 Signature verification failed`
BingX reconoce la clave, pero `BINGX_API_SECRET` no le corresponde. Crea una clave API nueva y copia las dos (el secreto solo se muestra una vez) en las variables de Railway.

## Pasar a dinero real
1. Primero `MODO=demo`, hasta ver al menos una entrada y un paso a breakeven. En BingX debe haber **un solo stop** por posición.
2. Comprueba que en la cuenta real no queden posiciones abiertas por el bot y que el USDT esté en **futuros perpetuos**.
3. Variables: `MODO=real`, `CONFIRMO_DINERO_REAL=SI`, `PARCIALES=0`, `RUTA_ESTADO=/data/estado.json` (en real no arranca si el estado no está en el Volume).
4. Para parar de abrir: `PAUSA=1`.
