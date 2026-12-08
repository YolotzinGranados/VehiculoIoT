# Backend FastAPI — Control IoT 1.3

## Preparación

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Completa `.env` con los datos de RDS y un `AUTH_SECRET_KEY` aleatorio. No compartas `.env` ni credenciales.

## Pruebas

```powershell
python -m pytest -q
python -m compileall -q app scripts tests
```

Las pruebas usan `FakeRDS`; no conectan con AWS.

## Crear el primer administrador

Después de confirmar el esquema de AWS, backup y roles:

```powershell
python -m scripts.create_admin
```

El script solicita username, correo, nombre y contraseña de forma interactiva. No almacena la contraseña en texto plano.

## Diagnóstico WSS independiente

```powershell
python -m scripts.ws_probe
```

Solicita las URL de API/WSS y permite iniciar sesión interactivamente o pegar un JWT existente. La contraseña/token no se muestran. Conecta por el subprotocolo `bearer`, prueba `ping/pong` y escucha eventos.

## Migraciones de autenticación

Los scripts `001_authentication_*` y `002_auth_schema_alignment_*` deben revisarse contra el esquema real antes de ejecutarse. No ejecutar `001_authentication_down.sql` en una base con datos de producción. Consultar `LEEME_FASE1.txt` y `frontend/docs/BACKEND_PREREQUISITES.md`.


## Asistente de voz y control temporal

El router `app.routers.voice_assistant` agrega sesiones efímeras para la aplicación `../frontend/voice-assistant/`. Instala `requirements-dev.txt` para incluir el SDK de Groq y `python-multipart`.

Variables adicionales del `.env`:

```env
GUEST_CONTROL_TTL_SECONDS=600
GUEST_CONTROL_VEHICLE_ID=1
GROQ_API_KEY=
VOICE_GROQ_STT_MODEL=whisper-large-v3-turbo
VOICE_MAX_AUDIO_BYTES=2000000
```

La sesión invitada no crea usuarios ni escribe filas en RDS. Solo se concede si `can_access_guest_vehicle` autoriza el vehículo configurado (activo, exhibición y sin asignación activa). El lease es local al proceso: ejecutar con `--workers 1`; no escalar horizontalmente sin mover el bloqueo a Redis u otro almacén compartido. Revisa `../voice-assistant/README.md` antes de habilitar control físico.

## Proveedor único del asistente

Groq es el único proveedor de voz. El campo multipart `provider` permanece por compatibilidad y acepta `groq` (predeterminado); otros valores se rechazan. El reconocimiento usa `VOICE_GROQ_STT_MODEL` y el intérprete determinista de Python; no hay segunda llamada LLM. Las variables antiguas de Gemini, `VOICE_DEFAULT_PROVIDER` y `VOICE_GROQ_CHAT_MODEL` ya no se utilizan y pueden retirarse del `.env` privado sin compartir sus valores. No se altera el catálogo ni el control físico. La activación por palabra Yolm es una etapa posterior.
