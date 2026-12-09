# Asistente de voz para excavadora IoT

Aplicación independiente, sin inicio de sesión visible, para controlar el vehículo configurado (por defecto, vehículo 1) mediante botones y voz. Se integra con la API FastAPI, RDS y el WSS existente. No es una simulación.

## Árbol de archivos

```text
backend/
  app/
    core/config.py
    main.py
    models/voice.py
    routers/voice_assistant.py
    services/guest_control.py
    services/guest_command_gate.py
    services/voice_interpreter.py
    websocket/router.py
    websocket/websocket_manager.py
  tests/test_guest_control.py
  tests/test_guest_command_gate.py
  requirements.txt
frontend/
  voice-assistant/
    index.html
    assets/app.js
    assets/styles.css
voice-assistant/
  README.md
backend/.env.example
```

## Funcionalidad

- La sesión temporal se solicita al pulsar **Conectar con excavadora**; abrir la página no reserva la placa. No pide correo, contraseña ni crea usuarios en RDS.
- Token firmado de corta duración, restringido a `GUEST_CONTROL_VEHICLE_ID` (por defecto 1).
- Lease exclusivo de la única placa ESP8266; impide que otras sesiones REST/WSS o DEMOs cambien el vehículo mientras el asistente tiene el control.
- Catálogo dinámico desde RDS: no se fijan IDs de comandos en el frontend.
- Solo se exponen comandos activos cuyo nombre esté reconocido por el firmware.
- Botones manuales envían comandos al backend por REST.
- Groq transcribe el audio y Python interpreta la orden y devuelven una propuesta. La voz nunca mueve el vehículo sin confirmación del usuario.
- La voz permite proponer LUCES, MUTE, VELOCIDAD y ENCENDIDO como alternancias con estado desconocido, mediante vocabulario explícito y advertencia antes de confirmar. No promete encender/apagar ni aumentar/disminuir. Los movimientos físicos de dirección y pala también requieren confirmación.
- DETENER tiene un botón dedicado y se envía directamente por REST, sin pasar por la IA. La compuerta del servidor lo coloca por delante de movimientos pendientes; la orden en curso termina primero.
- Grabación desde micrófono: máximo 8 segundos y 2 MB en la interfaz.

## Correspondencia con el firmware

El ESP8266 interpreta el campo `comando` y usa el código numérico para validación de rango. El backend toma el ID y el código del catálogo real de RDS; el frontend no inventa IDs.

| Catálogo / alias admitido | Orden física en firmware |
|---|---|
| `AVANZAR` | AVANZAR |
| `RETROCEDER` | RETROCEDER |
| `IZQUIERDA`, `GIRAR_IZQUIERDA` | IZQUIERDA |
| `DERECHA`, `GIRAR_DERECHA` | DERECHA |
| `SUBIR_PALA`, `SUBIR_BRAZO` | SUBIR_PALA |
| `BAJAR_PALA`, `BAJAR_BRAZO` | BAJAR_PALA |
| `PALA_IZQUIERDA`, `ABRIR_PALA` | PALA_IZQUIERDA |
| `PALA_DERECHA`, `CERRAR_PALA` | PALA_DERECHA |
| `ENCENDIDO`, `ENCENDER_CONTROL`, `APAGAR_CONTROL`, `ENCENDER`, `APAGAR`, `APAGADO`, `POWER` | ENCENDIDO |
| `MUTE`, `MUTEAR_SONIDO`, `MUTEAR`, `DESMUTEAR` | MUTE |
| `VELOCIDAD`, `CAMBIO_VELOCIDAD`, `SUBIR_VELOCIDAD`, `BAJAR_VELOCIDAD`, `AUMENTAR_VELOCIDAD`, `DISMINUIR_VELOCIDAD` | VELOCIDAD |
| `LUCES`, `ENCENDER_LUCES`, `APAGAR_LUCES` | LUCES |
| `DETENER`, `DETENER_TODO` | DETENER |

El catálogo de producción debe contener los nombres que correspondan a las órdenes que se desea habilitar. Los IDs y códigos históricos del SQL de ejemplo no se usan como valores fijos.

## Configuración del backend

Desde `backend/`, instala:

```bash
python -m pip install -r requirements-dev.txt
```

Usa `backend/.env.example` como plantilla y agrega estas variables al `.env` privado de la API, conservando los valores reales de RDS y autenticación:

```env
GUEST_CONTROL_TTL_SECONDS=600
GUEST_CONTROL_VEHICLE_ID=1
GROQ_API_KEY=
VOICE_GROQ_STT_MODEL=whisper-large-v3-turbo
VOICE_MAX_AUDIO_BYTES=2000000
```

La clave de Groq permanece en el servidor. No deben incluirse en JavaScript, GitHub Pages, el repositorio ni en archivos descargables. Groq aplica cuotas y precios según la cuenta; no se promete uso gratuito o ilimitado.

## Ejecución local

1. Configura el `.env` del backend con RDS, `AUTH_SECRET_KEY` (mínimo 32 caracteres), `ESP8266_WS_TOKEN` y las claves del proveedor.
2. Ejecuta FastAPI desde `backend/` con un solo worker:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

3. Sirve `frontend/voice-assistant/` mediante HTTPS o localhost. No abras el HTML como archivo `file://`; el micrófono necesita un contexto seguro. Si pruebas en local, agrega el origen exacto (por ejemplo, `http://localhost:5500`) a `FRONTEND_ALLOWED_ORIGINS` en `.env`, separado por comas.
4. Pulsa **Conectar con excavadora** para solicitar la sesión temporal y espera el evento `dispositivo_listo` del ESP8266. Al terminar, pulsa **Desconectar** para liberar la placa.
5. Prueba primero con el vehículo físicamente inmovilizado y con el área despejada.

La URL de API/WSS de esta versión está configurada en `frontend/voice-assistant/assets/app.js` como `https://44.196.22.143:8000`.

## Endpoints agregados

| Método | Ruta | Función |
|---|---|---|
| POST | `/invitado/sesion-control` | Crear lease temporal |
| DELETE | `/invitado/sesion-control` | Liberar lease |
| GET | `/invitado/vehiculos/{id}/comandos` | Catálogo permitido para el firmware |
| POST | `/invitado/vehiculos/{id}/movimientos` | Validar, registrar y notificar una orden |
| WS | `/invitado/ws/vehiculos/{id}` | Sesión WSS exclusiva |
| POST | `/voice/interpret` | Interpretar audio y devolver una propuesta, sin ejecutar |

El token se transmite como Bearer en REST y como subprotocolo WSS `guest-control`, nunca en la URL.

## Pruebas

Desde `backend/`:

```bash
python -m pytest -q
python -m compileall -q app scripts tests
```

Se agregaron `tests/test_guest_control.py`, `tests/test_guest_command_gate.py` y `tests/test_voice_validation.py` para validar alcance del token, exclusividad, rechazo de tokens alterados, prioridad de DETENER y filtrado de órdenes ambiguas o compuestas. Estas pruebas usan lógica local; no conectan a RDS ni mueven la excavadora.

## Publicación en GitHub Pages

El frontend está dentro de `frontend/voice-assistant/` para quedar bajo la carpeta que el repositorio documenta como frontend publicado. Si GitHub Pages ya publica `frontend/`, la ruta esperada será:

`https://yolotzingranados.github.io/VehiculoIoT/voice-assistant/`

Verifica en **Settings → Pages** cuál carpeta/branch se publica antes de anunciar el enlace. No cambies la fuente de Pages si actualmente publica el sitio principal desde otra configuración. El origen `https://yolotzingranados.github.io` ya está en la lista CORS del backend.

## Despliegue de API en EC2

No se ha desplegado esta rama en EC2. Para hacerlo después de revisar y aprobar el merge:

1. Respaldar el estado actual y actualizar el checkout a la rama aprobada.
2. Instalar `backend/requirements.txt` en el entorno virtual usado por el servicio.
3. Agregar las variables anteriores al archivo de entorno privado que ya utiliza el servicio.
4. Mantener **un solo worker**. El lease y el bloqueo de la placa viven en memoria del proceso; varios workers o instancias podrían otorgar leases simultáneos. Para escalar, primero migrar el lock a Redis/almacén compartido.
5. Reiniciar el servicio y revisar logs, `/health`, CORS y el handshake WSS.
6. No habilitar el control físico hasta confirmar en RDS el estado de exhibición del vehículo, el catálogo y la conexión real del ESP8266.

## Condiciones y límites de seguridad

- **Acceso invitado anónimo:** la sesión temporal no identifica a la persona; cualquier persona que pueda abrir el frontend publicado puede solicitar el control cuando el vehículo esté habilitado y la placa esté libre. No es autenticación de identidad. Si el uso no debe ser público, antes de publicar se necesita añadir un código de acceso validado por el servidor. Para una exhibición pública, mantén supervisión presencial y el vehículo físicamente asegurado cuando no se esté usando.

- El endpoint público solo emite una capacidad para el vehículo configurado, y además exige que `can_access_guest_vehicle` lo reconozca como vehículo activo de exhibición y sin asignación activa. Si el vehículo 1 está asignado o no está marcado para exhibición, la sesión será rechazada. Esta rama no modifica esa política ni RDS.
- El firmware subido tiene `PRUEBA_LOCAL_SERIE=true`; antes de uso normal debe cambiarse a `false` y volver a cargarse. Esta rama no modifica el firmware.
- El firmware usa una huella TLS fija; la rotación del certificado requiere actualizarla o migrar a validación por CA.
- El evento WSS confirma que el backend notificó al socket, no que el mecanismo físico haya ejecutado el movimiento. El firmware no envía ACK individual de cada orden.
- DETENER se envía sin IA y la compuerta del backend lo prioriza frente a movimientos en cola; no interrumpe una orden que ya se está enviando y no tiene ACK físico individual. No es un paro de emergencia certificado. Si falla Internet, API o WSS, la orden remota no puede llegar; se mantiene el fail-safe local del firmware.
- El lease es de proceso y requiere un worker. No es un mecanismo de exclusión distribuido.
- La IA puede equivocarse. Las órdenes ambiguas, negadas o compuestas se rechazan y toda propuesta de voz requiere confirmación humana.

## Identidad visual del asistente

El frontend independiente utiliza una copia de los tokens de CONTROL (azul profundo y verde lima), con acentos industriales amarillos y STOP rojo. Bootstrap 5.3.3 se carga por CDN con SRI; el CSS propio mantiene el diseño incluso si la CDN no está disponible. No se modifica CONTROL.

- Panel de voz y control manual adaptables a móvil/escritorio; favicon propio.
- Onda de audio real mediante Web Audio API, sin reproducción ni grabación adicional; se cierra el contexto al terminar, cancelar o salir de la página. Si no está disponible, se conserva la captura original.
- Diagnóstico API basado en la última respuesta HTTP y su latencia hasta cabeceras; WSS indica el socket del navegador, no ejecución física. RDS queda Sin verificar. IA refleja el último resultado. Consola local de hasta 40 eventos sin tokens ni audio; no persiste datos.
- La propuesta muestra código y JSON recibidos; no se inventan códigos. No se alteran las rutas, permisos, catálogo ni confirmación manual.
- Validación visual sugerida: escritorio, móvil 320–800 px, teclado, contraste, micrófono permitido/denegado y grabación cancelada; sin conectar hardware para la revisión visual. El control real sigue dependiendo del backend y la placa según el contrato existente.

## Reconocimiento de los 13 comandos del vehículo 1

Las transcripciones deben coincidir con una frase completa del vocabulario autorizado y el catálogo activo. Groq usa Whisper con contexto técnico, verbose_json y umbrales iniciales de calidad (no_speech_prob >= 0.6 o avg_logprob < -1.0); estos no son una garantía de detección de silencio y requieren calibración real. Repeticiones idénticas separadas por puntuación se resuelven como una propuesta; palabras adicionales o acciones distintas se rechazan. No se almacenan audios. Groq utiliza timeout de 30 s y sin reintentos automáticos. Los errores de proveedor se muestran sin credenciales. La prueba de voz sin placa no habilita ejecución física.

## Envío automático de prueba por WSS

Usa el mismo WSS de invitado. Tras recibir una interpretación válida y verificar la sesión y catálogo, el navegador envía automáticamente `{"tipo":"confirmar_prueba_voz","id_comando":1,"request_id":"identificador-unico"}`. El servidor valida sesión, vehículo y catálogo activo y responde únicamente al mismo socket con `movimiento_prueba`, `simulacion:true`, `confirmacion_fisica:false`, `estado_persistido:false`, ID, código y correlación. Nunca llama al servicio de movimientos ni envía a la placa, incluso si se conecta posteriormente. No hay reenvío automático. El mensaje es una prueba explícita de catálogo, no una autorización de movimiento ni comprobación de ejecución física. El evento automático es siempre simulado, aun con placa conectada. La confirmación física conserva REST y el botón solo aparece para propuestas físicas vigentes. No se reenvía al reconectar ni se emite una prueba si la pestaña está oculta al procesar el resultado. Postman puede usar una sesión propia con el subprotocolo `guest-control, TOKEN`; no admite observación simultánea con el mismo token. La consola del navegador muestra JSON enviado y recibido.

## Proveedor único del asistente

Groq es el único proveedor de voz. El campo multipart `provider` permanece por compatibilidad y acepta `groq` (predeterminado); otros valores se rechazan. El reconocimiento usa `VOICE_GROQ_STT_MODEL` y el intérprete determinista de Python; no hay segunda llamada LLM. Las variables antiguas de Gemini, `VOICE_DEFAULT_PROVIDER` y `VOICE_GROQ_CHAT_MODEL` ya no se utilizan y pueden retirarse del `.env` privado sin compartir sus valores. No se altera el catálogo ni el control físico. La activación por palabra Sol se describe en la sección siguiente.

## Sol: escucha local experimental

Habilita Sol tras conectar WSS y concede acceso al micrófono. Se requiere SpeechRecognition.processLocally y paquete es-ES disponible o instalable. No se usa reconocimiento remoto como alternativa. El motor local reconoce frases completas; en espera no se captura ni sube audio a Groq. Di «Sol» o «Hola Sol» por separado, espera el estado activo y pronuncia una instrucción. La captura comienza en speechstart y termina con el resultado local final; puede recortar el inicio o exceder 8 s según el navegador, pendiente de calibración. Groq sigue siendo el único intérprete remoto y el backend sigue validando los comandos. «Gracias Sol» cancela capturas y respuestas pendientes, invalida propuestas y vuelve a espera; no detiene físicamente la excavadora ni revierte eventos ya enviados. Apagar micrófono, ocultar pestaña o perder WSS cancela la escucha. No se almacenan transcripciones locales ambientales. El navegador necesita reconocer literalmente la palabra Sol; la precisión no está validada. No se promete compatibilidad universal. Sin cambios al backend.

## Diagnóstico local de Sol

Abre Diagnóstico de voz local, habilita Sol y activa voluntariamente Mostrar temporalmente la frase reconocida. Pronuncia Sol o Hola Sol por separado y observa motor, sonido, voz, frase, coincidencia y confianza si está disponible. El contador de solicitudes de voz a API mide intentos iniciados por el navegador, no consumo confirmado de Groq. La frase se muestra solo en memoria DOM, no se registra en consola ni se envía al servidor por diagnóstico; se borra al apagar, desconectar, ocultar, desmarcar o pulsar borrar. La activación acepta exclusivamente las frases completas «Sol» y «Hola Sol»; no activa por menciones dentro de otras frases. Los eventos del motor sin texto se registran en la consola local existente.

## Migración experimental a Vosk para Safari

Esta sección sustituye la implementación anterior con SpeechRecognition. SOL usa vosk-browser 0.0.8 (WASM/Worker) y vosk-model-small-es-0.42, publicados en assets/vosk por GitHub Pages. No hay fallback remoto. El modelo pesa aproximadamente 39 MB. El micrófono se habilita mediante clic y se usa un solo AudioContext; ScriptProcessorNode (API obsoleta pero disponible en navegadores objetivo) entrega PCM al reconocedor. Solo en estado activo se conserva pre-roll de hasta 450 ms y una instrucción de máximo 8 segundos; el resultado final local delimita el clip WAV mono PCM16 con tasa real. La palabra de activación se pronuncia por separado; espera el estado activo. Gracias Sol tiene prioridad sobre cualquier comando y descarta capturas pendientes. Las instrucciones durante una solicitud pendiente pueden descartarse; no hay cola. Si se oculta la página o se suspende el AudioContext se detiene la escucha. No se garantiza que Safari/iOS admita este motor hasta probar en dispositivos reales; HTTPS de API y WSS debe ser confiable en cada dispositivo. El umbral RMS 0.006 y delimitación final necesitan calibración acústica. La confianza local no se inventa. No cambia backend, control físico ni RDS.

## Interpretación híbrida de SOL

Whisper sigue siendo la primera etapa. Los alias completos existentes no requieren una segunda llamada. Para frases naturales sin alias, se evalúa un conjunto conservador de indicios explícitos (una sola intención, sin negaciones, parámetros ni múltiples órdenes); solo entonces Groq chat propone un nombre de comando o null. El backend vuelve a validar la propuesta y resuelve ID/código desde catálogo activo. No se ejecutan movimientos desde el modelo. El valor predeterminado de VOICE_GROQ_CHAT_MODEL es openai/gpt-oss-120b; si existe un valor anterior en .env, debe revisarse. No se requieren claves adicionales. Los fallos de Groq se rechazan sin reintentos. Las frases naturales no cubiertas por los indicios se rechazan; no es interpretación ilimitada. La latencia y consumo adicionales solo ocurren en candidatos semánticos. Las pruebas unitarias usan respuestas simuladas y no validan el modelo real. Se requiere actualizar backend y reiniciar Uvicorn tras integrar.

## DEMOS de prueba en SOL

Solo vehículo 1 e IDs 2, 3, 4, 5 y 6 activos. La consulta lee RDS y la simulación usa la secuencia y tiempos configurados, emitiendo eventos demo_prueba_* únicamente al WebSocket invitado. No usa DemoRunner, no envía a placa y no escribe RDS. Reconocimiento de peticiones mediante frases completas controladas después de Whisper, no inferencia libre del LLM. Límite 100 movimientos y cinco minutos; una simulación por socket; cancelación por botón, voz, apagado del micrófono o desconexión. El progreso representa emisión simulada, no ejecución física. No se habilita ejecución física de DEMOS en esta etapa. Requiere actualizar backend y frontend.

## Historial persistente de SOL

GET /invitado/vehiculos/1/historial reutiliza HistorialService.ultimos y sp_obtener_historial, con token invitado adjunto y autorización de vehículo antes y después de consultar. No escribe datos. El dump del repositorio denomina la tabla historial_comandos; no se modifica el esquema desplegado. Se muestran hasta 10 registros persistentes al conectar, al solicitar actualización y tras eventos de movimiento individual no simulado o respuesta de la API física. Las simulaciones permanecen en el monitor WSS separado. No se presume zona horaria de fechas MySQL sin offset. Al desconectar se limpian los registros visibles; una nueva sesión vuelve a leer RDS. Si falla una consulta se indica que los datos previos pueden estar desactualizados. El servicio existente limita la respuesta, no necesariamente la lectura del SP. No se agrega polling continuo.
