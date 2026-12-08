# Asistente de voz para excavadora IoT

Aplicación independiente para operar el vehículo 1 mediante botones y órdenes de voz. Se integra con la API FastAPI y el WSS del repositorio; no accede a MySQL desde el navegador.

## Estado de esta entrega

- Sesión de invitado temporal, sin formulario de usuario/contraseña y sin crear cuentas ni escribir filas en RDS.
- Un único lease de control activo para la única placa ESP8266.
- Catálogo de comandos leído desde la API; no se fijan IDs de comandos.
- Botones envían movimientos por REST.
- Gemini y Groq generan una propuesta; la aplicación no ejecuta hasta que el usuario confirma.
- STOP usa REST directamente, sin pasar por la interpretación de voz.
- La aplicación se sirve como contenido estático desde `frontend/`.

## Backend

Instala las dependencias de `backend/requirements.txt` en el entorno de la API. Configura en el `.env` privado del servidor:

```env
AUTH_SECRET_KEY=una_clave_larga_aleatoria_de_32_caracteres_o_mas
GUEST_CONTROL_TTL_SECONDS=600
GUEST_CONTROL_VEHICLE_ID=1
GEMINI_API_KEY=
GROQ_API_KEY=
VOICE_DEFAULT_PROVIDER=gemini
VOICE_GEMINI_MODEL=gemini-3.8-flash
VOICE_GROQ_STT_MODEL=whisper-large-v3-turbo
VOICE_GROQ_CHAT_MODEL=llama-3.3-70b-versatile
VOICE_MAX_AUDIO_BYTES=2000000
```

No coloques estas claves en el frontend, GitHub Pages ni en este README. Gemini/Groq requieren claves y cuotas de sus respectivos proveedores; no se garantiza uso gratuito o ilimitado.

## Frontend

Abre `frontend/index.html` desde un hosting HTTPS. El micrófono requiere contexto seguro (HTTPS o localhost). La URL API está configurada en `frontend/assets/app.js` como `https://44.196.22.143:8000`.

## Endpoints nuevos

- `POST /invitado/sesion-control`: solicita lease temporal para vehículo habilitado para exhibición.
- `DELETE /invitado/sesion-control`: libera el lease.
- `GET /invitado/vehiculos/{id}/comandos`: catálogo autorizado para esa sesión.
- `POST /invitado/vehiculos/{id}/movimientos`: registra y notifica un comando activo.
- `WS /invitado/ws/vehiculos/{id}`: conexión exclusiva de la sesión invitada.
- `POST /voice/interpret`: recibe audio y devuelve una propuesta validada; nunca mueve el vehículo.

El token se transmite como Bearer en REST y como subprotocolo WSS `guest-control`, nunca en la URL.

## Restricciones operativas importantes

1. El lease se mantiene en memoria del proceso. Ejecuta FastAPI con **un solo worker**. Antes de usar múltiples workers/instancias, debe migrarse el lock a Redis u otro almacén compartido.
2. El vehículo debe estar activo, marcado para exhibición y sin asignación activa en RDS. Esta aplicación no cambia esa configuración.
3. El vehículo 1 solo podrá abrir sesión si en RDS está habilitado como exhibición y no tiene una asignación activa. No se cambió esa condición ni se modificó RDS.
4. El ESP8266 debe estar conectado a `/ws/esp8266` y confirmar `vehiculo_configurado`.
5. El firmware cargado debe configurarse con `PRUEBA_LOCAL_SERIE=false` antes de operación normal; el archivo actual lo tiene en `true` y permite órdenes desde Monitor Serie.
6. El evento WSS `movimiento` confirma que el backend notificó; no demuestra que el mecanismo físico haya respondido.
7. El botón DETENER se envía directamente por REST y no pasa por IA. El backend actual no ofrece un canal de prioridad ni ACK físico: no debe considerarse un paro de emergencia certificado. Si se pierde red/API, la orden no puede llegar al servidor.
8. La interpretación de voz requiere permisos de micrófono y conexión a Internet. El audio se envía al proveedor seleccionado.
9. El lease y la suite automatizada no prueban movimiento físico. Las pruebas deben ejecutarse contra RDS simulado y el hardware solo en una zona controlada.

## Publicación

Publica únicamente `frontend/` en un hosting HTTPS. No se ha configurado GitHub Pages ni desplegado la API en EC2 desde esta rama. Primero valida los endpoints y el estado real del vehículo 1 en un entorno controlado.
