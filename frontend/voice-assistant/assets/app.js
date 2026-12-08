const API = "https://44.196.22.143:8000";
const VEHICLE_ID = 1;
const $ = (id) => document.getElementById(id);
let token = null, socket = null, commands = [], stopCommand = null;
let mediaRecorder = null, mediaStream = null, chunks = [], startedAt = 0, timer = null;
let proposal = null, ready = false, busy = false, discardRecording = false, interpreting = false;

function status(text, detail = "", ok = false) {
  $("statusText").textContent = text;
  $("detailText").textContent = detail;
  $("statusDot").classList.toggle("ready", ok);
}
async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(API + path, {...options, headers, cache:"no-store", mode:"cors", credentials:"omit"});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data?.error?.mensaje || data?.detail || `HTTP ${response.status}`;
    const code = data?.error?.codigo;
    throw new Error(path === "/voice/interpret" && typeof code === "string" && code.startsWith("GEMINI_") ? `${message} [${code}]` : message);
  }
  return data;
}
async function releaseToken(accessToken) {
  if (!accessToken) return;
  try {
    await fetch(API + "/invitado/sesion-control", {
      method:"DELETE", headers:{Authorization:`Bearer ${accessToken}`},
      cache:"no-store", mode:"cors", credentials:"omit", keepalive:true
    });
  } catch { /* El servidor libera el lease al cerrar WSS o al vencer el TTL. */ }
}
function controlsEnabled(value) {
  ready = value;
  document.querySelectorAll("#commandGrid button").forEach(b => b.disabled = !value || busy);
  $("stopButton").disabled = !value || !stopCommand;
  $("recordButton").disabled = !value;
}
async function startSession() {
  if (token || socket?.readyState === WebSocket.CONNECTING || socket?.readyState === WebSocket.OPEN) return;
  const connectButton = $("connectButton");
  const disconnectButton = $("disconnectButton");
  connectButton.disabled = true;
  connectButton.textContent = "Conectando…";
  status("Solicitando sesión temporal", "No se activará el micrófono hasta que pulses grabar.");
  try {
    const session = await api("/invitado/sesion-control", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({id_vehiculo:VEHICLE_ID})
    });
    token = session.access_token;
    socket = new WebSocket("wss://44.196.22.143:8000" + session.websocket, ["guest-control", token]);
    socket.onopen = async () => {
      disconnectButton.hidden = false;
      status("Sesión conectada", "Esperando confirmación de la placa ESP8266…", false);
      try {
        commands = (await api(`/invitado/vehiculos/${VEHICLE_ID}/comandos`)).filter(c => c.activo);
        stopCommand = commands.find(c => ["DETENER", "DETENER_TODO"].includes(c.nombre.trim().toUpperCase())) || null;
        renderCommands();
      } catch (e) { status("No se pudo cargar el catálogo", e.message); }
    };
    socket.onmessage = (event) => {
      let message; try { message = JSON.parse(event.data); } catch { return; }
      if (message.tipo === "dispositivo_listo" && message.id_vehiculo === VEHICLE_ID) {
        status("Excavadora lista", "Control autorizado y conexión con la placa confirmada.", true);
        controlsEnabled(true);
      } else if (message.tipo === "dispositivo_offline" || message.tipo === "dispositivo_desvinculado") {
        status("Excavadora desconectada", "No se enviarán movimientos hasta recuperar WSS.");
        controlsEnabled(false);
      } else if (message.tipo === "error") {
        status("Error del servidor", message.mensaje || "La sesión fue rechazada.");
        controlsEnabled(false);
      } else if (message.tipo === "estado_inicial") {
        status("Sesión abierta", "Verificando que la placa esté lista…");
      }
    };
    socket.onclose = async () => {
      controlsEnabled(false);
      const oldToken = token;
      token = null;
      await releaseToken(oldToken);
      disconnectButton.hidden = true;
      connectButton.disabled = false;
      connectButton.textContent = "Conectar de nuevo";
      status("Sesión cerrada", "Puedes volver a conectar cuando la placa esté disponible.");
    };
    socket.onerror = () => {
      controlsEnabled(false);
      status("Error de WebSocket", "Comprueba la conexión segura con el servidor.");
    };
  } catch (e) {
    const oldToken = token;
    token = null;
    await releaseToken(oldToken);
    connectButton.disabled = false;
    connectButton.textContent = "Intentar de nuevo";
    status("No fue posible iniciar", e.message);
  }
}
$("connectButton").addEventListener("click", startSession);
$("disconnectButton").addEventListener("click", () => {
  controlsEnabled(false);
  if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000, "Sesión cerrada por el usuario");
});
function renderCommands() {
  const grid = $("commandGrid"); grid.replaceChildren();
  for (const command of commands) {
    if (command.id_comando === stopCommand?.id_comando) continue;
    const button = document.createElement("button");
    button.textContent = command.nombre.replaceAll("_"," ");
    button.disabled = !ready;
    button.addEventListener("click", () => sendCommand(command));
    grid.append(button);
  }
  $("stopButton").disabled = !ready || !stopCommand;
}
async function sendCommand(command, isStop = false) {
  if (!token || !ready || (!isStop && busy)) return;
  if (!isStop) { busy = true; controlsEnabled(true); }
  try {
    const result = await api(`/invitado/vehiculos/${VEHICLE_ID}/movimientos`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({id_comando:command.id_comando})
    });
    if (isStop) {
      const persistence = result.estado_persistido === false ? " No se pudo guardar el estado en RDS." : "";
      status("Evento DETENER enviado a la placa", `Sin confirmación física individual.${persistence}`);
    } else {
      status("Orden registrada por API", `${command.nombre}. La confirmación de la API no prueba movimiento físico.`);
    }
  } catch (e) {
    status("No se pudo enviar la orden", e.message);
  } finally {
    if (!isStop) { busy = false; controlsEnabled(ready); renderCommands(); }
  }
}
$("stopButton").addEventListener("click", () => {
  if (!stopCommand) return status("STOP no disponible", "El catálogo no contiene DETENER.");
  // STOP usa la API directamente; no pasa por reconocimiento ni confirmación de voz.
  sendCommand(stopCommand, true);
});
$("recordButton").addEventListener("click", async () => {
  if (mediaRecorder?.state === "recording") { mediaRecorder.stop(); return; }
  if (interpreting) return;
  proposal = null;
  $("proposal").hidden = true;
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({audio:true});
    chunks = [];
    mediaRecorder = new MediaRecorder(mediaStream);
    mediaRecorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    mediaRecorder.onstop = submitAudio;
    startedAt = Date.now();
    discardRecording = false;
    mediaRecorder.start();
    $("cancelRecordButton").hidden = false;
    $("recordButton").textContent = "Detener grabación";
    $("recordStatus").textContent = "Grabando… máximo 8 segundos";
    timer = setTimeout(() => { if (mediaRecorder?.state === "recording") mediaRecorder.stop(); }, 8000);
  } catch (e) {
    $("recordStatus").textContent = "No se pudo acceder al micrófono: " + e.message;
  }
});
async function submitAudio() {
  clearTimeout(timer);
  const duration = Math.min(8000, Date.now() - startedAt);
  mediaStream?.getTracks().forEach(track => track.stop());
  mediaStream = null;
  $("recordButton").textContent = "Iniciar grabación";
  $("cancelRecordButton").hidden = true;
  if (discardRecording) {
    discardRecording = false;
    chunks = [];
    $("recordStatus").textContent = "Grabación cancelada; no se envió audio.";
    return;
  }
  interpreting = true;
  proposal = null;
  $("proposal").hidden = true;
  const recordingToken = token;
  $("recordStatus").textContent = "Interpretando audio…";
  try {
    const mime = mediaRecorder.mimeType || "audio/webm";
    const blob = new Blob(chunks, {type:mime});
    if (blob.size > 2_000_000) throw new Error("El audio supera 2 MB.");
    const extension = mime.includes("mp4") ? "m4a" : mime.includes("ogg") ? "ogg" : "webm";
    const form = new FormData();
    form.append("audio", blob, `orden.${extension}`);
    form.append("provider", $("provider").value);
    form.append("duration_ms", String(Math.max(1,duration)));
    const result = await api("/voice/interpret", {method:"POST", body:form});
    if (!recordingToken || recordingToken !== token || !ready) return;
    if (!result.valido) {
      const heard = result.transcripcion ? ` Escuché: «${result.transcripcion}».` : "";
      throw new Error((result.mensaje || "No se reconoció una orden válida.") + heard);
    }
    proposal = result;
    $("transcript").textContent = result.transcripcion;
    $("proposalCommand").textContent = result.comando;
    $("proposal").hidden = false;
    $("recordStatus").textContent = "Propuesta pendiente de confirmación.";
  } catch (e) {
    $("recordStatus").textContent = e.message;
    $("proposal").hidden = true;
  } finally {
    interpreting = false;
  }
}
$("cancelRecordButton").addEventListener("click", () => {
  if (mediaRecorder?.state === "recording") {
    discardRecording = true;
    mediaRecorder.stop();
  }
});
$("confirmButton").addEventListener("click", async () => {
  if (!proposal || !ready) return;
  const command = commands.find(c => c.id_comando === proposal.id_comando);
  if (!command) return status("Comando vencido", "Actualiza la sesión y el catálogo.");
  $("proposal").hidden = true;
  await sendCommand(command);
  proposal = null;
});
$("rejectButton").addEventListener("click", () => { proposal = null; $("proposal").hidden = true; $("recordStatus").textContent = "Propuesta descartada."; });
window.addEventListener("pagehide", () => {
  mediaStream?.getTracks().forEach(track => track.stop());
  if (token) fetch(API + "/invitado/sesion-control", {
    method:"DELETE", headers:{Authorization:`Bearer ${token}`}, keepalive:true, mode:"cors"
  }).catch(() => {});
  if (socket?.readyState === WebSocket.OPEN) socket.close();
});