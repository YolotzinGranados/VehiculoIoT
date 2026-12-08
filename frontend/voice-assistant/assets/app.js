const API = "https://44.196.22.143:8000";
const VEHICLE_ID = 1;
const $ = (id) => document.getElementById(id);
let token = null, socket = null, commands = [], stopCommand = null;
let mediaRecorder = null, mediaStream = null, chunks = [], startedAt = 0, timer = null;
let proposal = null, ready = false, busy = false, discardRecording = false, interpreting = false;
let audioContext = null, waveFrame = 0;
let voiceSession = false, requestingMic = false, recordingSessionToken = null;
let proposalExecutable = false;
let pendingTest = null;
let deviceEpoch = 0;
const movementHistory = [];
const seenMovementIds = new Set();

function movementRecord(message) {
  if (!message || message.id_vehiculo !== VEHICLE_ID) return null;
  if (message.tipo !== "movimiento" && message.tipo !== "movimiento_prueba") return null;
  if (message.tipo === "movimiento_prueba" && message.simulacion !== true) return null;
  if (typeof message.event_id !== "string" || !message.event_id.trim()
      || typeof message.comando !== "string" || !message.comando.trim()
      || !Number.isInteger(message.codigo) || !Number.isInteger(message.id_comando)) return null;
  if (seenMovementIds.has(message.event_id)) return null;
  seenMovementIds.add(message.event_id);
  const record = {
    id:message.event_id, command:message.comando, code:message.codigo,
    commandId:message.id_comando, origin:typeof message.origen === "string" ? message.origen : "No indicado",
    simulated:message.tipo === "movimiento_prueba", timestamp:message.marca_temporal
  };
  movementHistory.unshift(record);
  if (movementHistory.length > 10) movementHistory.pop();
  return record;
}
function movementDate(value) {
  const date = typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? new Date(value) : null;
  if (!date || !Number.isFinite(date.getTime())) return {day:"—", time:"—"};
  return {day:date.toLocaleDateString("es-MX"), time:date.toLocaleTimeString("es-MX",{hour12:false})};
}
function renderMovementHistory() {
  const latest = movementHistory[0];
  $("historyCount").textContent = movementHistory.length + " / 10";
  $("latestSymbol").textContent = latest ? commandSymbol(latest.command) : "—";
  $("latestCommand").textContent = latest ? latest.command.replaceAll("_"," ") : "Sin movimientos";
  $("latestMeta").textContent = latest ? "Código " + latest.code + " · ID " + latest.commandId + " · " + latest.origin : "Esperando un evento WSS.";
  $("latestKind").hidden = !latest;
  $("latestKind").textContent = latest ? (latest.simulated ? "Prueba WSS · Sin movimiento físico" : "Evento de movimiento · Sin confirmación física") : "";
  $("latestKind").dataset.kind = latest?.simulated ? "test" : "physical";
  const stamp = movementDate(latest?.timestamp);
  $("latestDate").textContent = stamp.day;
  $("latestTime").textContent = stamp.time;
  const body = $("movementHistory");
  body.replaceChildren();
  if (!latest) {
    const row = document.createElement("tr"), cell = document.createElement("td");
    cell.colSpan = 4; cell.className = "history-empty";
    cell.textContent = "Sin eventos de movimiento en esta sesión.";
    row.append(cell); body.append(row); return;
  }
  movementHistory.forEach((item, index) => {
    const row = document.createElement("tr");
    const number = document.createElement("td"); number.textContent = String(index + 1);
    const name = document.createElement("td");
    const label = document.createElement("strong"); label.textContent = item.command.replaceAll("_"," ");
    const kind = document.createElement("small"); kind.className = "event-kind";
    kind.dataset.kind = item.simulated ? "test" : "physical";
    kind.textContent = item.simulated ? "Prueba" : "Evento físico";
    name.append(label, kind);
    const code = document.createElement("td"); code.textContent = String(item.code);
    const time = document.createElement("td"), when = movementDate(item.timestamp);
    time.textContent = when.time;
    const day = document.createElement("small"); day.textContent = when.day; time.append(day);
    row.append(number, name, code, time); body.append(row);
  });
}
function resetMovementHistory() {
  movementHistory.length = 0; seenMovementIds.clear(); renderMovementHistory();
}
function logActivity(kind, message) {
  const item = document.createElement("li");
  item.textContent = new Date().toLocaleTimeString("es-MX") + " · " + kind + " · " + message;
  const list = $("activityLog");
  list.prepend(item);
  while (list.children.length > 40) list.lastElementChild.remove();
}
function serviceState(id, text, state = "") {
  $(id).textContent = text;
  $(id).dataset.state = state;
  if (id === "wsState") {
    $("monitorWsState").textContent = "WSS · " + text;
    $("monitorWsState").dataset.state = state;
  }
}
function showProposal(visible) {
  $("proposal").hidden = !visible;
  $("proposalEmpty").hidden = visible;
}
function idleWave() {
  const canvas = $("waveform"), ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#73859e";
  for (let x = 4; x < canvas.width; x += 10) ctx.fillRect(x, canvas.height / 2 - 1, 4, 2);
}
function stopWave() {
  cancelAnimationFrame(waveFrame);
  waveFrame = 0;
  if (audioContext) audioContext.close().catch(() => {});
  audioContext = null;
  $("recordButton").classList.remove("recording");
  idleWave();
}
function startWave(stream) {
  stopWave();
  $("recordButton").classList.add("recording");
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    audioContext = new AudioCtx();
    audioContext.resume().catch(() => {});
    const analyser = audioContext.createAnalyser();
    analyser.fftSize = 256;
    audioContext.createMediaStreamSource(stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    const canvas = $("waveform"), ctx = canvas.getContext("2d");
    if (!ctx) return;
    const draw = () => {
      analyser.getByteTimeDomainData(samples);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = "#a3e635";
      ctx.lineWidth = 2;
      ctx.beginPath();
      samples.forEach((sample, i) => {
        const x = i * canvas.width / (samples.length - 1), y = sample * canvas.height / 256;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      waveFrame = requestAnimationFrame(draw);
    };
    draw();
  } catch { stopWave(); }
}
function recordLabel(text) {
  $("recordLabel").textContent = text;
  $("recordButton").setAttribute("aria-label", text);
}
function commandSymbol(name) {
  const key = String(name).toUpperCase();
  if (/PALA|BRAZO/.test(key)) return /BAJAR|CERRAR|DERECHA/.test(key) ? "↘" : "↗";
  if (/AVANZAR/.test(key)) return "↑";
  if (/RETROCEDER/.test(key)) return "↓";
  if (/IZQUIERDA/.test(key)) return "←";
  if (/DERECHA/.test(key)) return "→";
  if (/LUZ|LUCES/.test(key)) return "☼";
  if (/MUTE|SONIDO/.test(key)) return "♪";
  if (/VELOCIDAD/.test(key)) return "◴";
  if (/ENCEND|APAG|POWER/.test(key)) return "⏻";
  return "◇";
}
idleWave();
logActivity("Sistema", "Preparado. Esperando conexión.");

function status(text, detail = "", ok = false) {
  $("statusText").textContent = text;
  $("detailText").textContent = detail;
  $("statusDot").classList.toggle("ready", ok);
  logActivity("Sesión", text);
}
async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const started = performance.now();
  let response;
  try {
    response = await fetch(API + path, {...options, headers, cache:"no-store", mode:"cors", credentials:"omit"});
  } catch (error) {
    serviceState("apiState", "Sin respuesta", "error");
    $("apiLatency").textContent = "— ms";
    logActivity("HTTP", "Sin respuesta: " + path);
    throw error;
  }
  serviceState("apiState", response.ok ? "Respuesta OK" : "HTTP " + response.status, response.ok ? "ok" : "error");
  $("apiLatency").textContent = Math.round(performance.now() - started) + " ms";
  logActivity("HTTP", (options.method || "GET") + " " + path + " · " + response.status);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data?.error?.mensaje || data?.detail || `HTTP ${response.status}`;
    const code = data?.error?.codigo;
    throw new Error(path === "/voice/interpret" && typeof code === "string" && (code.startsWith("GEMINI_") || code.startsWith("GROQ_")) ? `${message} [${code}]` : message);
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
function voiceAvailable() {
  return voiceSession && !!token && socket?.readyState === WebSocket.OPEN;
}
function refreshVoiceControls() {
  $("recordButton").disabled = !voiceAvailable() || interpreting || requestingMic || !!pendingTest;
  $("confirmButton").hidden = !(proposalExecutable && ready);
  $("confirmButton").disabled = !voiceAvailable() || busy || !!pendingTest || !proposal || !proposalExecutable || !ready;
  $("confirmButton").textContent = "Confirmar y ejecutar";
  $("rejectButton").textContent = proposalExecutable && ready ? "Descartar" : "Cerrar propuesta";
}
function revokeVoiceSession() {
  if (pendingTest) {
    clearTimeout(pendingTest.timer);
    pendingTest = null;
    $("recordStatus").textContent = "Sesión perdida; prueba WSS sin confirmar. No se reenviará.";
  }
  voiceSession = false;
  proposal = null;
  proposalExecutable = false;
  showProposal(false);
  if (mediaRecorder?.state === "recording") {
    discardRecording = true;
    mediaRecorder.stop();
  }
  refreshVoiceControls();
}
function controlsEnabled(value) {
  ready = value;
  $("stopButton").disabled = !value || !stopCommand;
  if (!value) { proposalExecutable = false; deviceEpoch++; }
  refreshVoiceControls();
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
    resetMovementHistory();
    socket = new WebSocket("wss://44.196.22.143:8000" + session.websocket, ["guest-control", token]);
    socket.onopen = async () => {
      serviceState("wsState", "Conectado", "ok");
      logActivity("WSS", "Conexión del navegador abierta");
      disconnectButton.hidden = false;
      status("Sesión conectada", "Consultando catálogo; la voz no requiere placa física.", false);
      connectButton.textContent = "Sesión conectada";
      const currentSocket = socket, currentToken = token;
      try {
        commands = (await api(`/invitado/vehiculos/${VEHICLE_ID}/comandos`)).filter(c => c.activo);
        stopCommand = commands.find(c => ["DETENER", "DETENER_TODO"].includes(c.nombre.trim().toUpperCase())) || null;
        refreshStopControl();
        if (socket === currentSocket && token === currentToken && socket?.readyState === WebSocket.OPEN && $("wsState").textContent === "Conectado") {
          voiceSession = true;
          refreshVoiceControls();
          if (!ready) status("Asistente disponible", "Puedes grabar sin placa. Los movimientos físicos están bloqueados.");
        }
      } catch (e) { revokeVoiceSession(); status("No se pudo cargar el catálogo", e.message); }
    };
    socket.onmessage = (event) => {
      let message; try { message = JSON.parse(event.data); } catch { return; }
      if (!message || typeof message !== "object") return;
      if (message.id_vehiculo != null && message.id_vehiculo !== VEHICLE_ID) return;
      if (movementRecord(message)) renderMovementHistory();
      logActivity("WSS", String(message.tipo || "Evento recibido"));
      if (message.tipo === "movimiento_prueba" || message.tipo === "error_prueba_voz") {
        logActivity("WSS", JSON.stringify(message));
        if (pendingTest && message.request_id === pendingTest.id) {
          clearTimeout(pendingTest.timer);
          pendingTest = null;
          $("recordStatus").textContent = message.tipo === "movimiento_prueba" && message.simulacion === true
            ? "Evento automático WSS recibido. Sin movimiento físico ni escritura en RDS." + (proposalExecutable && ready ? " La ejecución física requiere confirmación." : "")
            : "Prueba WSS rechazada.";
          refreshVoiceControls();
        }
        return;
      }
      if (message.tipo === "dispositivo_listo" && message.id_vehiculo === VEHICLE_ID) {
        status("Excavadora lista", "Control autorizado y conexión con la placa confirmada.", true);
        controlsEnabled(true);
      } else if (message.tipo === "dispositivo_offline" || message.tipo === "dispositivo_desvinculado") {
        status("Excavadora desconectada", "Puedes usar la voz si la sesión sigue activa. Movimientos físicos bloqueados.");
        controlsEnabled(false);
      } else if (message.tipo === "error") {
        status("Error del servidor", message.mensaje || "La sesión fue rechazada.");
        serviceState("wsState", "Error", "error");
        revokeVoiceSession();
        controlsEnabled(false);
      } else if (message.tipo === "estado_inicial") {
        if (!ready) status("Sesión abierta", "La voz no requiere placa; la placa solo es necesaria para mover.");
      }
    };
    socket.onclose = async () => {
      serviceState("wsState", "Desconectado");
      logActivity("WSS", "Conexión cerrada");
      revokeVoiceSession();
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
      serviceState("wsState", "Error", "error");
      revokeVoiceSession();
      controlsEnabled(false);
      status("Error de WebSocket", "Comprueba la conexión segura con el servidor.");
    };
  } catch (e) {
    const oldToken = token;
    token = null;
    await releaseToken(oldToken);
    connectButton.disabled = false;
    connectButton.textContent = "Intentar de nuevo";
    revokeVoiceSession();
    status("No fue posible iniciar", e.message);
  }
}
$("connectButton").addEventListener("click", startSession);
$("disconnectButton").addEventListener("click", () => {
  revokeVoiceSession();
  controlsEnabled(false);
  if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000, "Sesión cerrada por el usuario");
});
function refreshStopControl() {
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
    if (!isStop) { busy = false; controlsEnabled(ready); refreshStopControl(); }
  }
}
$("stopButton").addEventListener("click", () => {
  if (!stopCommand) return status("STOP no disponible", "El catálogo no contiene DETENER.");
  // STOP usa la API directamente; no pasa por reconocimiento ni confirmación de voz.
  sendCommand(stopCommand, true);
});
$("recordButton").addEventListener("click", async () => {
  if (mediaRecorder?.state === "recording") { mediaRecorder.stop(); return; }
  if (interpreting || requestingMic || pendingTest || !voiceAvailable()) return;
  requestingMic = true;
  const captureToken = token;
  refreshVoiceControls();
  $("heardText").textContent = "Esperando audio…";
  proposal = null;
  proposalExecutable = false;
  showProposal(false);
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({audio:true});
    if (!voiceAvailable() || token !== captureToken) {
      mediaStream.getTracks().forEach(track => track.stop());
      mediaStream = null;
      return;
    }
    recordingSessionToken = captureToken;
    chunks = [];
    mediaRecorder = new MediaRecorder(mediaStream);
    mediaRecorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    mediaRecorder.onstop = submitAudio;
    startedAt = Date.now();
    discardRecording = false;
    mediaRecorder.start();
    $("cancelRecordButton").hidden = false;
    recordLabel("Detener grabación");
    startWave(mediaStream);
    $("recordStatus").textContent = "Grabando… máximo 8 segundos";
    timer = setTimeout(() => { if (mediaRecorder?.state === "recording") mediaRecorder.stop(); }, 8000);
  } catch (e) {
    mediaStream?.getTracks().forEach(track => track.stop());
    mediaStream = null;
    stopWave();
    $("recordStatus").textContent = "No se pudo acceder al micrófono: " + e.message;
  } finally {
    requestingMic = false;
    refreshVoiceControls();
  }
});
async function submitAudio() {
  clearTimeout(timer);
  const duration = Math.min(8000, Date.now() - startedAt);
  mediaStream?.getTracks().forEach(track => track.stop());
  mediaStream = null;
  recordLabel("Iniciar grabación");
  stopWave();
  $("cancelRecordButton").hidden = true;
  if (discardRecording || !voiceAvailable() || recordingSessionToken !== token) {
    discardRecording = false;
    chunks = [];
    $("recordStatus").textContent = "Grabación cancelada; no se envió audio.";
    $("heardText").textContent = "Grabación cancelada.";
    refreshVoiceControls();
    return;
  }
  interpreting = true;
  proposal = null;
  showProposal(false);
  const recordingToken = recordingSessionToken;
  const physicallyReadyAtSubmission = ready;
  const epochAtSubmission = deviceEpoch;
  refreshVoiceControls();
  $("recordStatus").textContent = "Interpretando audio…";
  $("heardText").textContent = "Interpretando…";
  serviceState("aiState", "Interpretando");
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
    if (!recordingToken || recordingToken !== token || !voiceAvailable()) {
      serviceState("aiState", "Sin verificar");
      return;
    }
    $("heardText").textContent = result.transcripcion || "No se detectó transcripción.";
    serviceState("aiState", result.valido ? "Propuesta válida" : "Orden rechazada", result.valido ? "ok" : "");
    logActivity("IA", result.valido ? "Propuesta válida; sin ejecutar" : "Propuesta rechazada");
    if (!result.valido) {
      const heard = result.transcripcion ? ` Escuché: «${result.transcripcion}».` : "";
      throw new Error((result.mensaje || "No se reconoció una orden válida.") + heard);
    }
    proposal = result;
    proposalExecutable = physicallyReadyAtSubmission && ready && deviceEpoch === epochAtSubmission;
    $("transcript").textContent = result.transcripcion;
    $("proposalCommand").textContent = result.comando;
    $("proposalCode").textContent = result.codigo ?? "No disponible";
    $("proposalJson").textContent = JSON.stringify(result, null, 2);
    const isToggle = ["LUCES", "MUTE", "VELOCIDAD", "ENCENDIDO"].includes(String(result.comando).trim().toUpperCase());
    $("toggleWarning").hidden = !isToggle;
    showProposal(true);
    // Cada interpretación válida emite exactamente una prueba; nunca llama a sendCommand.
    // La propuesta física sigue separada y solo se habilita con placa y confirmación.
    sendAutomaticPreview(result, recordingToken);
    refreshVoiceControls();
  } catch (e) {
    $("recordStatus").textContent = e.message;
    if ($("aiState").textContent === "Interpretando") {
      serviceState("aiState", "Error", "error");
      $("heardText").textContent = "Sin transcripción disponible.";
      logActivity("IA", "Interpretación no disponible");
    }
    showProposal(false);
  } finally {
    interpreting = false;
    refreshVoiceControls();
  }
}
$("cancelRecordButton").addEventListener("click", () => {
  if (mediaRecorder?.state === "recording") {
    discardRecording = true;
    mediaRecorder.stop();
  }
});
function sendAutomaticPreview(result, expectedToken) {
  if (result?.valido !== true || !expectedToken || expectedToken !== token || !voiceAvailable() || pendingTest || document.hidden) {
    $("recordStatus").textContent = "Prueba automática no enviada: sesión no disponible.";
    return;
  }
  const command = commands.find(c => c.id_comando === result.id_comando && c.nombre === result.comando && c.codigo === result.codigo && c.activo);
  if (!command) {
    proposalExecutable = false;
    $("recordStatus").textContent = "Catálogo no coincide con la propuesta; vuelve a conectar.";
    return;
  }
  try {
    const id = crypto.randomUUID();
    const message = {tipo:"confirmar_prueba_voz", id_comando:command.id_comando, request_id:id};
    pendingTest = {id, timer:setTimeout(() => {
      pendingTest = null;
      $("recordStatus").textContent = "Sin respuesta WSS; no se reenviará la prueba.";
      refreshVoiceControls();
    }, 8000)};
    socket.send(JSON.stringify(message));
    logActivity("WSS automático enviado", JSON.stringify(message));
    $("recordStatus").textContent = "Prueba automática WSS enviada; esperando respuesta.";
  } catch {
    if (pendingTest) clearTimeout(pendingTest.timer);
    pendingTest = null;
    $("recordStatus").textContent = "No se pudo enviar la prueba WSS.";
  }
}
$("confirmButton").addEventListener("click", async () => {
  if (!proposal || !voiceAvailable() || !proposalExecutable || !ready || busy || pendingTest || document.hidden) return;
  const command = commands.find(c => c.id_comando === proposal.id_comando);
  if (!command) return status("Comando vencido", "Actualiza la sesión y el catálogo.");
  showProposal(false);
  proposal = null;
  proposalExecutable = false;
  refreshVoiceControls();
  await sendCommand(command);
});
$("rejectButton").addEventListener("click", () => { proposal = null; proposalExecutable = false; showProposal(false); refreshVoiceControls(); $("recordStatus").textContent = "Propuesta cerrada. No se ejecutó una orden física desde esta acción."; });
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    proposalExecutable = false;
    deviceEpoch++;
    if (mediaRecorder?.state === "recording") { discardRecording = true; mediaRecorder.stop(); }
    refreshVoiceControls();
  }
});
window.addEventListener("pagehide", () => {
  revokeVoiceSession();
  stopWave();
  mediaStream?.getTracks().forEach(track => track.stop());
  if (token) fetch(API + "/invitado/sesion-control", {
    method:"DELETE", headers:{Authorization:`Bearer ${token}`}, keepalive:true, mode:"cors"
  }).catch(() => {});
  if (socket?.readyState === WebSocket.OPEN) socket.close();
});