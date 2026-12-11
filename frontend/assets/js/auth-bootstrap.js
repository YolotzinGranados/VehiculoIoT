import { APP_CONFIG } from './config/app-config.js';
import { setAccessToken, clearAccessToken } from './api/http-client.js';

const appRoot = document.querySelector('.app-shell');
if (appRoot) appRoot.hidden = true;

const authRoot = document.createElement('main');
authRoot.id = 'auth-root';
authRoot.className = 'auth-shell';
document.body.prepend(authRoot);

let currentUser = null;
let currentAccessToken = null;
let csrfToken = null;
let refreshTimer = null;
let guestExpiryTimer = null;
let guestExperience = null;

function escapeHTML(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[char]);
}

function stopSessionTimers() {
  window.clearTimeout(refreshTimer);
  window.clearTimeout(guestExpiryTimer);
  refreshTimer = null;
  guestExpiryTimer = null;
}

function clearLocalSession() {
  stopSessionTimers();
  try { window.__CONTROL_IOT_SHUTDOWN__?.(); } catch { /* cierre local seguro */ }
  window.__CONTROL_IOT_SHUTDOWN__ = undefined;
  guestExperience?.destroy();
  guestExperience = null;
  clearAccessToken();
  currentAccessToken = null;
  csrfToken = null;
  currentUser = null;
  if (appRoot) appRoot.hidden = true;
  authRoot.hidden = false;
}

function renderLogin(message = '') {
  authRoot.hidden = false;
  authRoot.innerHTML = `
    <section class="auth-card">
      <div class="auth-brand">
        <span class="auth-symbol">◈</span>
        <div>
          <p>YOLO · INTERNET OF THINGS</p>
          <h1>CONTROL <span>IoT</span></h1>
        </div>
      </div>
      <h2>Iniciar sesión</h2>
      <p class="auth-muted">Accede a tu cuenta para utilizar la plataforma.</p>
      <form id="login-form">
        <label for="login-email">Usuario o correo electrónico</label>
        <input id="login-email" type="text" autocapitalize="none" spellcheck="false" autocomplete="username" required maxlength="254">
        <label for="login-password">Contraseña</label>
        <input id="login-password" type="password" autocomplete="current-password" required>
        <button type="submit" class="auth-primary">Iniciar sesión</button>
      </form>
      <button id="guest-access" class="auth-secondary" type="button" disabled>Acceso temporal de invitado</button>
      <p id="auth-message" role="status" aria-live="polite">${escapeHTML(message)}</p>
    </section>`;

  document.getElementById('login-form')?.addEventListener('submit', login);
  prepareGuestLogin();
}

async function guestRequest(path, options = {}) {
  const response = await fetch(`${APP_CONFIG.API_BASE_URL}/invitado/v2${path}`, {
    method: options.method || 'GET', credentials: 'omit', cache: 'no-store',
    headers: { Accept: 'application/json', ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}),
      ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data?.error?.mensaje || `Error HTTP ${response.status}`);
  return data;
}

async function prepareGuestLogin() {
  const button = document.getElementById('guest-access');
  if (!button) return;
  try {
    const info = await guestRequest('/disponibilidad');
    if (!button.isConnected || !info.simulacion || !info.habilitado || !info.modulos?.length) return;
    button.disabled = false;
    button.textContent = 'Entrar como invitado (simulación)';
    button.addEventListener('click', async () => {
      button.disabled = true;
      const loginForm = document.getElementById('login-form');
      loginForm?.querySelectorAll('input, button').forEach(node => { node.disabled = true; });
      try {
        const module = info.modulos.includes('control') ? 'control' : info.modulos[0];
        const session = await guestRequest('/sesiones', { method: 'POST', body: { modulo: module } });
        if (button.isConnected) showGuestSession(session);
        else await guestRequest('/sesiones/' + encodeURIComponent(session.id_sesion), { method: 'DELETE', token: session.access_token });
      } catch (error) {
        const feedback = document.getElementById('auth-message');
        if (feedback) feedback.textContent = error.message;
        button.disabled = false;
        loginForm?.querySelectorAll('input, button').forEach(node => { node.disabled = false; });
      }
    });
  } catch { /* Old API or offline: keep disabled. */ }
}

function showGuestSession(session) {
  const sid = encodeURIComponent(session.id_sesion);
  const token = session.access_token;
  authRoot.innerHTML = `<section class="auth-card"><h2>Sesión temporal</h2>
    <p>Modo de prueba: sin conexión física al ESP8266.</p>
    <p id="guest-v2-time" role="timer"></p><p id="guest-v2-status" role="status">Conectando…</p>
    <h3>Permisos vigentes</h3><div id="guest-v2-modules"></div>
    <button id="guest-v2-close" type="button" class="auth-secondary">Finalizar sesión</button></section>`;
  const time = document.getElementById('guest-v2-time');
  const status = document.getElementById('guest-v2-status');
  const modules = document.getElementById('guest-v2-modules');
  let deadline = performance.now() + Number(session.segundos_restantes) * 1000;
  let ended = false, timer, heartbeat, socket;
  function refresh(data) {
    if (data.simulacion !== true || data.control_fisico_habilitado !== false) return;
    deadline = performance.now() + Number(data.segundos_restantes) * 1000;
    modules.textContent = Object.keys(data.permisos || {}).filter(key => data.permisos[key] === true).join(' · ') || 'Sin permisos';
  }
  async function finish(message) {
    if (ended) return;
    ended = true; clearInterval(timer); clearInterval(heartbeat); socket?.close();
    try { await guestRequest('/sesiones/' + sid, { method: 'DELETE', token }); }
    catch { message += ' No se confirmó el cierre en RDS; consulta al administrador.'; }
    renderLogin(message);
  }
  refresh(session);
  timer = setInterval(() => {
    const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
    time.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')} restantes`;
    if (seconds === 0) void finish('La sesión terminó.');
  }, 250);
  document.getElementById('guest-v2-close').addEventListener('click', () => finish('Sesión finalizada.'));
  try {
    const url = new URL(APP_CONFIG.API_BASE_URL);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    url.pathname = url.pathname.replace(/\/$/, '') + '/invitado/v2/ws/sesiones/' + sid;
    socket = new WebSocket(url, ['bearer', token]);
    socket.onopen = () => { status.textContent = 'Sesión conectada'; heartbeat = setInterval(() => { if (socket.readyState === WebSocket.OPEN) socket.send('ping'); }, 5000); };
    socket.onmessage = event => { try { const data = JSON.parse(event.data); if (data.tipo === 'sesion') refresh(data); } catch { void finish('Respuesta inválida del servidor.'); } };
    socket.onclose = () => { if (!ended) void finish('Conexión de sesión terminada.'); };
    socket.onerror = () => { if (!ended) void finish('No se pudo conectar la sesión.'); };
  } catch { void finish('No se pudo conectar la sesión.'); }
}

async function postAuth(path, body = {}) {
  const headers = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  };

  if (csrfToken && (path === 'refresh' || path === 'logout')) {
    headers['X-CSRF-Token'] = csrfToken;
  }

  const response = await fetch(`${APP_CONFIG.API_BASE_URL}/auth/${path}`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
    mode: 'cors',
    credentials: 'include',
    cache: 'no-store',
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      data?.error?.mensaje ||
      data?.detail ||
      data?.mensaje ||
      `Error HTTP ${response.status}`
    );
  }

  if (data.csrf_token) csrfToken = data.csrf_token;
  return data;
}

async function login(event) {
  event.preventDefault();

  const form = event.currentTarget;
  const button = form.querySelector('[type="submit"]');
  const message = document.getElementById('auth-message');

  button.disabled = true;
  message.textContent = 'Verificando credenciales…';

  try {
    const result = await postAuth('login', {
      email: document.getElementById('login-email').value.trim(),
      password: document.getElementById('login-password').value,
    });

    await openSession(result);
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function refreshAccessToken() {
  const result = await postAuth('refresh', {});

  if (!result.access_token) {
    throw new Error('El servidor no devolvió un nuevo token de acceso.');
  }

  currentAccessToken = result.access_token;
  setAccessToken(result.access_token);
  return result;
}

function scheduleRefresh(expiresIn) {
  window.clearTimeout(refreshTimer);

  const seconds = Number(expiresIn);
  if (!Number.isFinite(seconds) || seconds <= 0) return;

  const delay = Math.max(1000, (seconds - 60) * 1000);

  refreshTimer = window.setTimeout(async () => {
    try {
      const tokens = await refreshAccessToken();
      scheduleRefresh(tokens.expires_in);
    } catch (error) {
      clearLocalSession();
      renderLogin(`La sesión expiró: ${error.message}`);
    }
  }, delay);
}

async function openSession(result) {
  if (!result?.access_token || !result?.usuario) {
    throw new Error('La API no devolvió una sesión válida.');
  }

  stopSessionTimers();
  currentUser = result.usuario;
  currentAccessToken = result.access_token;
  csrfToken = result.csrf_token || null;
  setAccessToken(result.access_token);

  const roles = Array.isArray(currentUser.roles) ? currentUser.roles : [];

  if (roles.includes('guest')) {
    clearLocalSession();
    renderLogin('El acceso con cuentas de invitado heredadas ya no está disponible.');
    return;
  }

  if (roles.includes('admin')) {
    scheduleRefresh(result.expires_in);
    renderAdmin();
    return;
  }

  if (roles.includes('user')) {
    scheduleRefresh(result.expires_in);
    await openUserApplication();
    return;
  }

  clearLocalSession();
  renderLogin('La cuenta no tiene un perfil autorizado.');
}

async function apiFetch(path, options = {}) {
  if (!currentAccessToken) {
    throw new Error('La sesión no tiene un token de acceso. Inicia sesión nuevamente.');
  }

  const method = options.method || 'GET';
  const headers = {
    Accept: 'application/json',
    Authorization: `Bearer ${currentAccessToken}`,
  };

  if (options.body !== undefined) headers['Content-Type'] = 'application/json';

  const response = await fetch(`${APP_CONFIG.API_BASE_URL}${path}`, {
    method,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    mode: 'cors',
    credentials: 'omit',
    cache: 'no-store',
  });

  const raw = await response.text();
  let data = null;

  if (raw) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = raw;
    }
  }

  if (!response.ok) {
    const detail = data?.error?.mensaje || data?.detail || data?.mensaje || `Error HTTP ${response.status}`;
    throw new Error(detail);
  }

  return data;
}

const modules = [
  ['modelos', '▱', 'Modelos', 'Catálogo de modelos registrados'],
  ['inventario', '▦', 'Inventario', 'Vehículos, disponibilidad y exhibición'],
  ['clientes', '♙', 'Clientes', 'Cuentas de compradores'],
  ['asignaciones', '⇄', 'Asignaciones', 'Vehículos asignados a clientes'],
  ['demos', '▶', 'Demostraciones', 'Secuencias de operación y exhibición'],
  ['auditoria', '◷', 'Actividad', 'Historial y trazabilidad del sistema'],
  ['invitados', '◎', 'Invitados', 'Permisos temporales y reservas pendientes'],
];

function adminShell(title, active, content) {
  authRoot.hidden = false;
  authRoot.innerHTML = `
    <div class="admin-layout">
      <aside class="admin-sidebar">
        <div class="admin-brand">
          <span class="admin-brand-icon">◈</span>
          <div><strong>CONTROL IoT</strong><small>PLATAFORMA EMPRESARIAL</small></div>
        </div>
        <div class="admin-user">
          <div class="admin-avatar">${escapeHTML((currentUser?.nombre || 'A').slice(0, 1).toUpperCase())}</div>
          <div>
            <strong>${escapeHTML(currentUser?.nombre || currentUser?.email || 'Administrador')}</strong>
            <small>Administrador</small>
          </div>
        </div>
        <nav class="admin-navigation" aria-label="Navegación administrativa">
          <span class="admin-nav-label">OVERVIEW</span>
          <button class="admin-nav-item ${active === 'inicio' ? 'active' : ''}" data-page="inicio" type="button"><span>⌂</span>Dashboard</button>
          <span class="admin-nav-label">MANAGEMENT</span>
          ${modules.map(([id, icon, label]) => `
            <button class="admin-nav-item ${active === id ? 'active' : ''}" data-page="${id}" type="button">
              <span>${icon}</span>${label}
            </button>`).join('')}
        </nav>
        <button id="logout-button" class="admin-logout" type="button">↪ Cerrar sesión</button>
      </aside>
      <main class="admin-main">
        <header class="admin-topbar">
          <div class="admin-search-placeholder"><span>⌕</span> CONTROL IoT / ADMINISTRACIÓN</div>
          <div class="admin-top-actions">
            <span class="admin-top-role">ADMIN</span>
            <span class="admin-top-avatar">${escapeHTML((currentUser?.nombre || 'A').slice(0, 1).toUpperCase())}</span>
          </div>
        </header>
        <section class="admin-content">
          <div class="admin-page-heading">
            <div><p class="admin-breadcrumb">PANEL DE CONTROL</p><h1>${escapeHTML(title)}</h1></div>
            ${active !== 'inicio' ? '<button class="admin-secondary" data-page="inicio" type="button">← Dashboard</button>' : ''}
          </div>
          ${content}
        </section>
      </main>
    </div>`;

  document.getElementById('logout-button')?.addEventListener('click', logout);
  authRoot.querySelectorAll('[data-page]').forEach((button) => {
    button.addEventListener('click', () => openAdminPage(button.dataset.page));
  });
}

async function renderAdmin() {
  const cards = modules.map(([id, icon, label, description]) => `
    <button class="admin-module-card" data-page="${id}" type="button">
      <span class="admin-module-icon">${icon}</span>
      <span class="admin-module-arrow">↗</span>
      <strong>${label}</strong>
      <small>${description}</small>
    </button>`).join('');

  adminShell('Dashboard', 'inicio', `
    <div class="admin-welcome">
      <div>
        <span class="admin-eyebrow">CENTRO DE OPERACIONES</span>
        <h2>Buenos días, ${escapeHTML(currentUser?.nombre || 'Administrador')}</h2>
        <p>Resumen de vehículos, clientes y actividad de la plataforma.</p>
      </div>
      <div class="admin-welcome-symbol">◈</div>
    </div>
    <div id="admin-dashboard-data">
      <div class="admin-loading">Consultando indicadores de RDS…</div>
    </div>
    <div class="admin-section-heading">
      <div><h2>Gestión de la plataforma</h2><p>Accede a los módulos administrativos.</p></div>
    </div>
    <div class="admin-module-grid">${cards}</div>`);

  try {
    const stats = await apiFetch('/admin/dashboard');
    const target = document.getElementById('admin-dashboard-data');
    if (!target) return;
    const unassigned = Math.max(0, Number(stats.vehiculos_activos || 0) - Number(stats.asignaciones_activas || 0));
    const assignedPct = Number(stats.vehiculos_activos || 0)
      ? Math.round((Number(stats.asignaciones_activas || 0) / Number(stats.vehiculos_activos)) * 100)
      : 0;

    target.innerHTML = `
      <div class="admin-stat-grid">
        <article class="admin-stat-card"><span class="admin-stat-icon">▣</span><small>Vehículos activos</small><strong>${Number(stats.vehiculos_activos || 0).toLocaleString('es-MX')}</strong><em>Inventario registrado: ${Number(stats.vehiculos_total || 0)}</em></article>
        <article class="admin-stat-card"><span class="admin-stat-icon">♙</span><small>Clientes activos</small><strong>${Number(stats.clientes_activos || 0).toLocaleString('es-MX')}</strong><em>Cuentas con perfil usuario</em></article>
        <article class="admin-stat-card"><span class="admin-stat-icon">⇄</span><small>Asignaciones activas</small><strong>${Number(stats.asignaciones_activas || 0).toLocaleString('es-MX')}</strong><em>Vehículos vinculados a clientes</em></article>
        <article class="admin-stat-card"><span class="admin-stat-icon">▶</span><small>DEMO disponibles</small><strong>${Number(stats.demos_activas || 0).toLocaleString('es-MX')}</strong><em>Secuencias habilitadas</em></article>
      </div>
      <div class="admin-dashboard-grid">
        <article class="admin-dashboard-panel">
          <div class="admin-panel-heading"><div><p class="admin-eyebrow">INVENTARIO</p><h3>Disponibilidad de vehículos</h3></div><button class="admin-text-action" data-page="inventario" type="button">Ver inventario →</button></div>
          <div class="admin-inventory-total"><strong>${Number(stats.vehiculos_activos || 0)}</strong><span>vehículos activos</span></div>
          <div class="admin-progress-track"><span style="width:${assignedPct}%"></span></div>
          <div class="admin-progress-legend"><span><i class="admin-dot assigned"></i> Asignados <b>${Number(stats.asignaciones_activas || 0)}</b></span><span><i class="admin-dot available"></i> Sin asignar <b>${unassigned}</b></span></div>
        </article>
        <article class="admin-dashboard-panel admin-status-panel">
          <div class="admin-panel-heading"><div><p class="admin-eyebrow">ACCESOS</p><h3>Perfiles registrados</h3></div></div>
          <div class="admin-profile-row"><span class="admin-profile-symbol">♙</span><div><strong>Clientes</strong><small>Control de vehículos asignados</small></div><b>${Number(stats.clientes_activos || 0)}</b></div>
          <div class="admin-profile-row"><span class="admin-profile-symbol">◎</span><div><strong>Invitados</strong><small>Sesiones de exhibición</small></div><b>${Number(stats.invitados_activos || 0)}</b></div>
          <div class="admin-profile-row"><span class="admin-profile-symbol">◈</span><div><strong>Administrador</strong><small>Gestión de la plataforma</small></div><b>Activo</b></div>
        </article>
      </div>`;
    target.querySelectorAll('[data-page]').forEach((button) => {
      button.addEventListener('click', () => openAdminPage(button.dataset.page));
    });
  } catch (error) {
    const target = document.getElementById('admin-dashboard-data');
    if (target) target.innerHTML = `<div class="admin-error"><strong>No se pudieron cargar los indicadores.</strong><p>${escapeHTML(error.message)}</p><button class="admin-action" id="dashboard-retry" type="button">Reintentar</button></div>`;
    document.getElementById('dashboard-retry')?.addEventListener('click', renderAdmin);
  }
}

async function openAdminPage(page) {
  if (page === 'inicio') return renderAdmin();
  if (page === 'modelos') return renderVehicles('modelos');
  if (page === 'inventario') return renderVehicles('inventario');
  if (page === 'clientes') return renderClients();
  if (page === 'asignaciones') return renderAssignments();
  if (page === 'demos') return renderDemos();
  if (page === 'auditoria') return renderAudit();
  if (page === 'invitados') return renderGuestSettings();
}

const guestPermissionFields = [
  ['permitir_control', 'CONTROL'],
  ['permitir_sol', 'SOL'],
  ['permitir_demos', 'DEMOS'],
  ['permitir_gemelo_digital', 'Gemelo digital'],
  ['permitir_laboratorio_cv', 'Laboratorio de visión artificial'],
  ['permitir_laboratorio_sensorial', 'Laboratorio sensorial'],
];

async function renderGuestSettings() {
  adminShell('Gestión de invitados', 'invitados', `
    <div class="admin-section-heading"><div><h2>Acceso temporal sin cuenta</h2>
    <p>Configura permisos y límites. La activación está limitada al modo de simulación.</p></div></div>
    <section id="guest-settings-data" class="admin-data-panel" aria-live="polite">Consultando configuración…</section>
    <section id="guest-reservations-data" class="admin-data-panel" aria-live="polite">Consultando reservas…</section>
    <section id="guest-supervision-data" class="admin-data-panel" aria-live="polite">Consultando supervisor…</section>`);
  const target = document.getElementById('guest-settings-data');
  const reservations = document.getElementById('guest-reservations-data');
  const supervision = document.getElementById('guest-supervision-data');
  if (supervision) {
    apiFetch('/admin/invitados/supervision').then(result => {
      if (!supervision.isConnected) return;
      supervision.textContent = 'Supervisor: ' + (result.saludable === true ? 'Operativo' : 'No confirmado') + ' · Intervalo: ' + Number(result.intervalo_segundos) + ' s · Pendientes en última consulta: ' + Number(result.pendientes_ultima_consulta);
    }).catch(error => { supervision.textContent = 'No se pudo consultar el supervisor: ' + error.message; });
  }
  const enabled = value => value === true || value === 1;
  try {
    const config = await apiFetch('/admin/invitados/configuracion');
    const mode = await guestRequest('/disponibilidad').catch(() => ({ simulacion: false }));
    if (!target.isConnected) return;
    target.innerHTML = `
      <form id="guest-settings-form" class="admin-form">
        <h3>Configuración de acceso</h3>
        <p>Acceso global: <strong>${enabled(config.habilitado) ? 'Habilitado en RDS (requiere revisión)' : 'Deshabilitado'}</strong></p>
        <label><input type="checkbox" name="habilitado" ${mode.simulacion ? (enabled(config.habilitado) ? 'checked' : '') : 'disabled'}> Habilitar sesiones de simulación</label>
        <div class="admin-form-grid">
          <label>Duración en minutos<input name="duracion_minutos" type="number" min="1" max="30" step="1" required value="${escapeHTML(config.duracion_minutos)}"></label>
          <label>Máximo de movimientos por DEMO<input name="max_movimientos_demo" type="number" min="1" max="30" step="1" required value="${escapeHTML(config.max_movimientos_demo)}"></label>
          <label>Máximo de duración de DEMO (segundos)<input name="max_duracion_demo_segundos" type="number" min="1" max="180" step="1" required value="${escapeHTML(config.max_duracion_demo_segundos)}"></label>
        </div>
        <h3>Módulos permitidos</h3>
        ${guestPermissionFields.map(([key, label]) => `<label><input type="checkbox" name="${key}" ${enabled(config[key]) ? 'checked' : ''}> ${label}</label>`).join('')}
        <p>La activación solo está disponible en una instancia aislada sin hardware.</p>
        <button class="admin-action" type="submit">Guardar configuración</button>
        <p id="guest-settings-feedback" role="status"></p>
      </form>`;
    const form = target.querySelector('form');
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const button = form.querySelector('[type="submit"]');
      const feedback = form.querySelector('#guest-settings-feedback');
      const body = { habilitado: mode.simulacion === true && form.elements.namedItem('habilitado').checked };
      for (const [key] of guestPermissionFields) body[key] = form.elements.namedItem(key).checked;
      for (const key of ['duracion_minutos', 'max_movimientos_demo', 'max_duracion_demo_segundos']) {
        const value = Number(form.elements.namedItem(key).value);
        if (!Number.isSafeInteger(value) || value < 1 || value > (key === 'max_duracion_demo_segundos' ? 180 : 30)) { feedback.textContent = 'Introduce límites enteros positivos válidos.'; return; }
        body[key] = value;
      }
      button.disabled = true;
      try {
        await apiFetch('/admin/invitados/configuracion', { method: 'PUT', body });
        if (target.isConnected) await renderGuestSettings();
      } catch (error) { feedback.textContent = error.message; }
      finally { button.disabled = false; }
    });
  } catch (error) { target.textContent = `No se pudo cargar la configuración: ${error.message}`; }
  try {
    const result = await apiFetch('/admin/invitados/reservas-pendientes');
    if (!reservations.isConnected) return;
    if (!Array.isArray(result.reservas)) throw new Error('Respuesta de reservas inválida');
    reservations.innerHTML = `<h3>Reservas pendientes</h3><p>${result.bloqueado ? 'Dispositivo bloqueado por reserva pendiente.' : 'Sin bloqueo por reservas persistentes.'}</p>
      <div class="admin-table-wrap"><table class="admin-table"><thead><tr><th>Sesión</th><th>Vehículo</th><th>Estado</th><th>Expiración</th><th>Vencida</th></tr></thead>
      <tbody>${result.reservas.map(row => `<tr><td>${escapeHTML(row.id_sesion)}</td><td>${escapeHTML(row.id_vehiculo)}</td><td>${escapeHTML(row.estado)}</td><td>${escapeHTML(row.expiracion)}</td><td>${enabled(row.vencida) ? 'Sí' : 'No'}</td></tr>`).join('')}</tbody></table></div>
      <button id="guest-reservations-refresh" class="admin-secondary" type="button">Actualizar</button>`;
    reservations.querySelector('button').addEventListener('click', renderGuestSettings);
  } catch (error) { reservations.textContent = `No se pudo verificar el bloqueo de reservas: ${error.message}`; }
}

let adminVehiclePage = 'inventario';

async function renderVehicles(page) {
  adminVehiclePage = page;
  const title = page === 'modelos' ? 'Catálogo de modelos' : 'Inventario de vehículos';
  adminShell(title, page, `
    <div class="admin-section-heading">
      <div><h2>${title}</h2><p>${page === 'modelos' ? 'Resumen agrupado de los modelos registrados.' : 'Controla disponibilidad, asignaciones y unidades de exhibición.'}</p></div>
      ${page === 'inventario' ? '<button class="admin-action" id="new-vehicle" type="button">+ Registrar vehículo</button>' : ''}
    </div>
    <div id="admin-data" class="admin-data-panel">Cargando inventario…</div>`);

  document.getElementById('new-vehicle')?.addEventListener('click', () => showVehicleForm());
  await loadVehicles();
}

async function loadVehicles() {
  const target = document.getElementById('admin-data');
  if (!target) return;

  target.textContent = 'Consultando inventario…';

  try {
    const vehicles = await apiFetch('/admin/vehiculos');

    if (!Array.isArray(vehicles) || vehicles.length === 0) {
      target.innerHTML = '<p>No hay vehículos registrados. Utiliza “Registrar vehículo” para agregar el primero.</p>';
      return;
    }

    if (adminVehiclePage === 'modelos') {
      const grouped = new Map();
      vehicles.forEach((vehicle) => {
        const model = vehicle.modelo || 'Modelo sin especificar';
        grouped.set(model, [...(grouped.get(model) || []), vehicle]);
      });
      target.innerHTML = `
        <div class="admin-model-grid">
          ${[...grouped.entries()].map(([model, rows]) => `
            <article class="admin-model-card">
              <span class="admin-module-icon">▱</span>
              <strong>${escapeHTML(model)}</strong>
              <small>${rows.length} vehículo(s)</small>
              <p>${rows.map((item) => escapeHTML(item.nombre)).join(' · ')}</p>
            </article>`).join('')}
        </div>`;
      return;
    }

    target.innerHTML = `
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr>
            <th>ID</th><th>Nombre</th><th>Modelo</th><th>Microcontrolador</th><th>Asignación</th><th>Exhibición</th><th>Estado</th><th>Acciones</th>
          </tr></thead>
          <tbody>
            ${vehicles.map((vehicle) => `
              <tr>
                <td>#${escapeHTML(vehicle.id_vehiculo)}</td>
                <td><strong>${escapeHTML(vehicle.nombre)}</strong></td>
                <td>${escapeHTML(vehicle.modelo || '—')}</td>
                <td>${escapeHTML(vehicle.microcontrolador || '—')}</td>
                <td>${vehicle.asignado ? `Asignado a ${escapeHTML(vehicle.cliente || 'cliente')}` : 'Disponible'}</td>
                <td><span class="admin-status-pill ${vehicle.es_exhibicion ? 'is-enabled' : ''}">${vehicle.es_exhibicion ? 'Habilitada' : 'Desactivada'}</span></td>
                <td>${vehicle.activo ? 'Activo' : 'Inactivo'}</td>
                <td class="admin-actions-cell">
                  ${!vehicle.asignado ? `<button class="admin-action" data-edit="${Number(vehicle.id_vehiculo)}" type="button">Editar</button>
                  <button class="admin-secondary" data-exhibition="${Number(vehicle.id_vehiculo)}" data-enabled="${vehicle.es_exhibicion ? '1' : '0'}" type="button">${vehicle.es_exhibicion ? 'Quitar DEMO' : 'Habilitar DEMO'}</button>
                  <button class="admin-danger" data-delete="${Number(vehicle.id_vehiculo)}" type="button">Eliminar</button>` : '<span class="admin-muted">Protegido por asignación</span>'}
                </td>
              </tr>`).join('')}
          </tbody>
        </table>
      </div>`;

    target.querySelectorAll('[data-edit]').forEach((button) => {
      button.addEventListener('click', () => {
        const vehicle = vehicles.find((item) => Number(item.id_vehiculo) === Number(button.dataset.edit));
        if (vehicle && !vehicle.asignado) showVehicleForm(vehicle);
      });
    });

    target.querySelectorAll('[data-exhibition]').forEach((button) => {
      button.addEventListener('click', async () => {
        const id = Number(button.dataset.exhibition);
        const enabled = button.dataset.enabled !== '1';
        button.disabled = true;
        try {
          await apiFetch(`/admin/vehiculos/${id}/exhibicion`, {
            method: 'POST',
            body: { es_exhibicion: enabled },
          });
          await loadVehicles();
        } catch (error) {
          alert(error.message);
          button.disabled = false;
        }
      });
    });

    target.querySelectorAll('[data-delete]').forEach((button) => {
      button.addEventListener('click', () => deleteVehicle(Number(button.dataset.delete)));
    });
  } catch (error) {
    target.innerHTML = `
      <div class="admin-error">
        <strong>No se pudo consultar el inventario.</strong>
        <p>${escapeHTML(error.message)}</p>
      </div>`;
  }
}

function showVehicleForm(vehicle = null) {
  const target = document.getElementById('admin-data');
  if (!target) return;

  target.innerHTML = `
    <form id="vehicle-form" class="admin-form">
      <h3>${vehicle ? 'Editar vehículo' : 'Registrar vehículo'}</h3>
      <label>Nombre<input name="nombre" required maxlength="80" value="${escapeHTML(vehicle?.nombre || '')}"></label>
      <label>Modelo<input name="modelo" maxlength="80" value="${escapeHTML(vehicle?.modelo || '')}"></label>
      <label>Descripción<input name="descripcion" maxlength="255" value="${escapeHTML(vehicle?.descripcion || '')}"></label>
      <label>Microcontrolador<input name="microcontrolador" maxlength="50" value="${escapeHTML(vehicle?.microcontrolador || 'ESP8266')}"></label>
      ${vehicle ? `<label class="admin-check"><input name="activo" type="checkbox" ${vehicle.activo ? 'checked' : ''}> Vehículo activo</label>` : ''}
      <div class="admin-form-actions">
        <button class="admin-action" type="submit">${vehicle ? 'Guardar cambios' : 'Crear vehículo'}</button>
        <button class="admin-secondary" type="button" id="cancel-form">Cancelar</button>
      </div>
      <p id="vehicle-form-message" role="status"></p>
    </form>`;

  document.getElementById('cancel-form')?.addEventListener('click', loadVehicles);

  document.getElementById('vehicle-form')?.addEventListener('submit', async (event) => {
    event.preventDefault();

    const form = event.currentTarget;
    const message = document.getElementById('vehicle-form-message');
    const submitButton = form.querySelector('[type="submit"]');
    const formData = new FormData(form);

    const body = {
      nombre: String(formData.get('nombre') || '').trim(),
      modelo: String(formData.get('modelo') || '').trim() || null,
      descripcion: String(formData.get('descripcion') || '').trim() || null,
      microcontrolador: String(formData.get('microcontrolador') || '').trim() || null,
    };

    if (vehicle) body.activo = formData.get('activo') === 'on';

    submitButton.disabled = true;
    message.textContent = 'Guardando…';

    try {
      await apiFetch(
        vehicle ? `/vehiculos/${vehicle.id_vehiculo}/actualizar` : '/vehiculos',
        { method: 'POST', body }
      );
      await loadVehicles();
    } catch (error) {
      message.textContent = error.message;
      submitButton.disabled = false;
    }
  });
}

async function deleteVehicle(id) {
  if (!Number.isInteger(id) || id <= 0) return;

  if (!confirm(`¿Eliminar el vehículo ${id}? Esta operación puede afectar datos relacionados.`)) return;

  try {
    await apiFetch(`/vehiculos/${id}/eliminar`, { method: 'POST', body: {} });
    await loadVehicles();
  } catch (error) {
    alert(`No se pudo eliminar: ${error.message}`);
  }
}

async function renderDemos(message = '') {
  adminShell('Demostraciones', 'demos', `
    <div class="admin-section-heading">
      <div>
        <h2>DEMO sin movimientos</h2>
        <p>Se muestran únicamente secuencias que no tienen ningún registro en demo_movimientos.</p>
      </div>
      <button class="admin-danger" id="cleanup-empty-demos" type="button">
        <i class="bi bi-trash3" aria-hidden="true"></i> Eliminar DEMOs vacías
      </button>
    </div>
    <div id="admin-demo-message" role="status" aria-live="polite">${escapeHTML(message)}</div>
    <div id="admin-data" class="admin-data-panel">Consultando DEMOs vacías…</div>`);

  const target = document.getElementById('admin-data');
  const cleanupButton = document.getElementById('cleanup-empty-demos');

  async function loadEmptyDemos() {
    const empty = await apiFetch('/admin/demos-sin-movimientos');
    if (!Array.isArray(empty)) throw new Error('La API no devolvió una lista válida.');

    cleanupButton.disabled = empty.length === 0;
    cleanupButton.textContent = empty.length
      ? `Eliminar DEMOs vacías (${empty.length})`
      : 'No hay DEMOs vacías';

    if (!empty.length) {
      target.innerHTML = `
        <div class="admin-empty-state">
          <i class="bi bi-check-circle" aria-hidden="true"></i>
          <h3>Todo está en orden</h3>
          <p>No hay demostraciones sin movimientos registrados.</p>
        </div>`;
      return;
    }

    target.innerHTML = `
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr><th>Vehículo</th><th>ID vehículo</th><th>DEMO</th><th>ID DEMO</th><th>Movimientos</th></tr></thead>
          <tbody>${empty.map(item => `
            <tr>
              <td><strong>${escapeHTML(item.vehiculo || '—')}</strong></td>
              <td>#${Number(item.id_vehiculo)}</td>
              <td>${escapeHTML(item.demo || '—')}</td>
              <td>#${Number(item.id_demo)}</td>
              <td><span class="admin-status-pill">${Number(item.movimientos)} movimientos</span></td>
            </tr>`).join('')}
          </tbody>
        </table>
      </div>
      <p class="admin-muted">La eliminación usa el procedimiento almacenado y borra la DEMO vacía; no modifica las DEMOs que sí tienen movimientos.</p>`;
  }

  try {
    await loadEmptyDemos();
  } catch (error) {
    target.innerHTML = `<div class="admin-error"><strong>No se pudieron consultar las DEMOs.</strong><p>${escapeHTML(error.message)}</p></div>`;
    cleanupButton.disabled = true;
  }

  cleanupButton?.addEventListener('click', async () => {
    if (cleanupButton.disabled) return;
    if (!confirm('Se eliminarán todas las DEMOs que actualmente tienen cero movimientos. Las DEMOs con movimientos se conservarán. ¿Deseas continuar?')) return;

    cleanupButton.disabled = true;
    cleanupButton.textContent = 'Eliminando…';
    const messageBox = document.getElementById('admin-demo-message');

    try {
      const result = await apiFetch('/admin/demos/eliminar-vacias', { method: 'POST', body: {} });
      const summary = `Eliminadas: ${Number(result.total_eliminadas || 0)}. Omitidas: ${Number(result.total_omitidas || 0)}.`;
      await renderDemos(summary);
    } catch (error) {
      if (messageBox) messageBox.textContent = `No se completó la limpieza: ${error.message}`;
      cleanupButton.disabled = false;
      cleanupButton.textContent = 'Reintentar limpieza';
    }
  });
}

async function renderAudit() {
  adminShell('Auditoría y soporte', 'auditoria', `
    <div class="admin-section-heading">
      <div><h2>Historial por vehículo</h2><p>Consulta los últimos movimientos individuales registrados.</p></div>
    </div>
    <div id="admin-data" class="admin-data-panel">Cargando…</div>`);

  const target = document.getElementById('admin-data');

  try {
    const vehicles = await apiFetch('/vehiculos?incluir_detalle=false');

    if (!Array.isArray(vehicles) || vehicles.length === 0) {
      target.textContent = 'No hay vehículos registrados.';
      return;
    }

    target.innerHTML = vehicles.map((vehicle) => `
      <div class="admin-list-item">
        <div>
          <strong>${escapeHTML(vehicle.nombre || `Vehículo ${vehicle.id_vehiculo}`)}</strong>
          <small>Vehículo ${escapeHTML(vehicle.id_vehiculo)}</small>
        </div>
        <button class="admin-action" data-history="${Number(vehicle.id_vehiculo)}" type="button">Ver historial</button>
      </div>`).join('');

    target.querySelectorAll('[data-history]').forEach((button) => {
      button.addEventListener('click', async () => {
        try {
          const data = await apiFetch(`/vehiculos/${button.dataset.history}/historial`);
          target.innerHTML = `
            <button class="admin-secondary" id="history-back" type="button">← Volver</button>
            <pre class="admin-json">${escapeHTML(JSON.stringify(data, null, 2))}</pre>`;
          document.getElementById('history-back')?.addEventListener('click', renderAudit);
        } catch (error) {
          alert(error.message);
        }
      });
    });
  } catch (error) {
    target.textContent = error.message;
  }
}

async function renderClients() {
  adminShell('Clientes', 'clientes', `
    <div class="admin-section-heading">
      <div><h2>Directorio de clientes</h2><p>Crea cuentas con perfil Usuario. La contraseña inicial la define el administrador y debe compartirse de forma segura.</p></div>
      <button class="admin-action" id="new-client" type="button">+ Nuevo cliente</button>
    </div>
    <div id="admin-data" class="admin-data-panel">Cargando clientes…</div>`);
  document.getElementById('new-client')?.addEventListener('click', showCustomerForm);
  await loadClients();
}

async function loadClients() {
  const target = document.getElementById('admin-data');
  if (!target) return;
  target.textContent = 'Consultando clientes…';
  try {
    const clients = await apiFetch('/admin/clientes');
    if (!Array.isArray(clients) || !clients.length) {
      target.innerHTML = '<p>Aún no hay clientes registrados. Crea el primer cliente para poder asignarle un vehículo.</p>';
      return;
    }
    target.innerHTML = `
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr><th>ID</th><th>Cliente</th><th>Usuario</th><th>Correo</th><th>Vehículos</th><th>Estado</th></tr></thead>
          <tbody>${clients.map((client) => `
            <tr>
              <td>#${Number(client.id_usuario)}</td>
              <td><strong>${escapeHTML(client.nombre)}</strong></td>
              <td>${escapeHTML(client.username || '—')}</td>
              <td>${escapeHTML(client.email || '—')}</td>
              <td>${Number(client.vehiculos_asignados || 0)}</td>
              <td><span class="admin-status-pill ${client.activo ? 'is-enabled' : ''}">${client.activo ? 'Activo' : 'Inactivo'}</span></td>
            </tr>`).join('')}</tbody>
        </table>
      </div>`;
  } catch (error) {
    target.innerHTML = `<div class="admin-error"><strong>No se pudieron consultar los clientes.</strong><p>${escapeHTML(error.message)}</p></div>`;
  }
}

function showCustomerForm() {
  const target = document.getElementById('admin-data');
  if (!target) return;
  target.innerHTML = `
    <form id="customer-form" class="admin-form admin-form-wide">
      <div><p class="admin-eyebrow">NUEVA CUENTA</p><h3>Registrar cliente</h3><p class="admin-muted">Se creará con el perfil <strong>user</strong>. Después podrás asignarle uno o más vehículos.</p></div>
      <div class="admin-form-grid">
        <label>Nombre completo<input name="nombre" required minlength="2" maxlength="120" autocomplete="name"></label>
        <label>Nombre de usuario<input name="username" requiredminlength="3" maxlength="80" pattern="[A-Za-z0-9_.\-]+"autocomplete="username"></label>
        <label>Correo electrónico<input name="email" type="email" required maxlength="254" autocomplete="email"></label>
        <label>Contraseña inicial<input name="password" type="password" required minlength="12" maxlength="128" autocomplete="new-password"><small>Mínimo 12 caracteres, con mayúsculas, minúsculas y números.</small></label>
      </div>
      <div class="admin-form-actions">
        <button class="admin-action" type="submit">Crear cuenta de cliente</button>
        <button class="admin-secondary" id="cancel-client" type="button">Cancelar</button>
      </div>
      <p id="customer-form-message" class="admin-form-message" role="status"></p>
    </form>`;
  document.getElementById('cancel-client')?.addEventListener('click', loadClients);
  document.getElementById('customer-form')?.addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    const message = document.getElementById('customer-form-message');
    const values = new FormData(form);
    const body = {
      nombre: String(values.get('nombre') || '').trim(),
      username: String(values.get('username') || '').trim(),
      email: String(values.get('email') || '').trim(),
      password: String(values.get('password') || ''),
    };
    button.disabled = true;
    message.textContent = 'Creando cuenta…';
    try {
      const result = await apiFetch('/admin/clientes', { method: 'POST', body });
      await loadClients();
      const targetNow = document.getElementById('admin-data');
      if (targetNow) {
        const notice = document.createElement('p');
        notice.className = 'admin-success-note';
        notice.textContent = `Cliente creado correctamente. ID ${result.id_usuario}. La contraseña no se volverá a mostrar.`;
        targetNow.prepend(notice);
      }
    } catch (error) {
      message.textContent = error.message;
      button.disabled = false;
    }
  });
}

async function renderAssignments() {
  adminShell('Asignaciones', 'asignaciones', `
    <div class="admin-section-heading">
      <div><h2>Asignación de vehículos</h2><p>Vincula una unidad disponible con una cuenta de cliente. Cada vehículo solo puede tener una asignación activa.</p></div>
    </div>
    <div id="assignment-form-host"></div>
    <div id="admin-data" class="admin-data-panel">Cargando asignaciones…</div>`);
  await loadAssignments();
}

async function loadAssignments() {
  const target = document.getElementById('admin-data');
  const formHost = document.getElementById('assignment-form-host');
  if (!target || !formHost) return;
  target.textContent = 'Consultando asignaciones…';
  formHost.textContent = 'Preparando formularios…';

  try {
    const [assignments, clients, inventory] = await Promise.all([
      apiFetch('/admin/asignaciones'),
      apiFetch('/admin/clientes'),
      apiFetch('/admin/vehiculos'),
    ]);

    const activeAssignments = assignments.filter(item =>
      item.estado === 'activa' && !item.fecha_revocacion
    );
    const activeClients = clients.filter(client => client.activo);
    const availableVehicles = inventory.filter(vehicle =>
      vehicle.activo && !vehicle.asignado && !vehicle.es_exhibicion
    );

    formHost.innerHTML = `
      <section class="admin-form admin-form-wide">
        <div><p class="admin-eyebrow">ASIGNACIÓN DE UNIDADES</p><h3>Asignar vehículo a cliente</h3>
          <p class="admin-muted">Cada vehículo puede tener un solo cliente activo. Un cliente puede tener varios vehículos.</p></div>
        <form id="assignment-form" class="admin-assignment-form">
          <label>Cliente<select name="id_usuario" required ${activeClients.length ? '' : 'disabled'}>
            <option value="">Selecciona un cliente</option>
            ${activeClients.map(client => `<option value="${Number(client.id_usuario)}">${escapeHTML(client.nombre)} · ${escapeHTML(client.email)}</option>`).join('')}
          </select></label>
          <label>Vehículo disponible<select name="id_vehiculo" required ${availableVehicles.length ? '' : 'disabled'}>
            <option value="">Selecciona un vehículo</option>
            ${availableVehicles.map(vehicle => `<option value="${Number(vehicle.id_vehiculo)}">${escapeHTML(vehicle.nombre)} · #${Number(vehicle.id_vehiculo)}</option>`).join('')}
          </select></label>
          <button class="admin-action" type="submit" ${activeClients.length && availableVehicles.length ? '' : 'disabled'}>Asignar vehículo</button>
        </form>
        ${!activeClients.length ? '<p class="admin-muted">Primero registra un cliente activo.</p>' : ''}
        ${!availableVehicles.length ? '<p class="admin-muted">No hay vehículos disponibles. Los vehículos de exhibición no se pueden asignar a clientes.</p>' : ''}
      </section>

      <section class="admin-form admin-form-wide" style="margin-top:22px">
        <div><p class="admin-eyebrow">PERMISOS DE DEMOSTRACIÓN</p><h3>Asignar varias DEMOs a un cliente</h3>
          <p class="admin-muted">Selecciona un cliente, uno de sus vehículos y marca todas las DEMOs a las que tendrá acceso.</p></div>
        <form id="demo-assignment-form">
          <div class="admin-form-grid">
            <label>Cliente<select id="demo-client" required ${activeClients.length ? '' : 'disabled'}>
              <option value="">Selecciona un cliente</option>
              ${activeClients.map(client => `<option value="${Number(client.id_usuario)}">${escapeHTML(client.nombre)} · ${escapeHTML(client.email)}</option>`).join('')}
            </select></label>
            <label>Vehículo asignado<select id="demo-vehicle" required disabled><option value="">Primero selecciona un cliente</option></select></label>
          </div>
          <div id="demo-assignment-options" class="admin-demo-assignment-options">Selecciona el cliente y el vehículo para cargar sus DEMOs.</div>
          <div class="admin-form-actions">
            <button class="admin-action" type="submit" disabled id="save-demo-assignment">Guardar DEMOs seleccionadas</button>
          </div>
          <p id="demo-assignment-feedback" class="admin-form-message" role="status" aria-live="polite"></p>
        </form>
      </section>`;

    document.getElementById('assignment-form')?.addEventListener('submit', async event => {
      event.preventDefault();
      const form = event.currentTarget;
      const button = form.querySelector('[type="submit"]');
      const values = new FormData(form);
      button.disabled = true;
      try {
        await apiFetch('/admin/asignaciones', {
          method: 'POST',
          body: { id_usuario: Number(values.get('id_usuario')), id_vehiculo: Number(values.get('id_vehiculo')) },
        });
        await loadAssignments();
      } catch (error) {
        alert(error.message);
        button.disabled = false;
      }
    });

    const demoClient = document.getElementById('demo-client');
    const demoVehicle = document.getElementById('demo-vehicle');
    const demoOptions = document.getElementById('demo-assignment-options');
    const saveDemoButton = document.getElementById('save-demo-assignment');
    const demoFeedback = document.getElementById('demo-assignment-feedback');

    async function loadDemoOptions() {
      const userId = Number(demoClient.value);
      const vehicleId = Number(demoVehicle.value);
      if (!userId || !vehicleId) {
        demoOptions.textContent = 'Selecciona un cliente y uno de sus vehículos asignados.';
        saveDemoButton.disabled = true;
        return;
      }
      demoOptions.textContent = 'Cargando DEMOs del vehículo…';
      saveDemoButton.disabled = true;
      try {
        const demos = await apiFetch(`/admin/clientes/${userId}/vehiculos/${vehicleId}/demos`);
        const activeDemos = demos.filter(demo => demo.activo);
        if (!activeDemos.length) {
          demoOptions.innerHTML = '<p class="admin-muted">Este vehículo no tiene DEMOs activas. Crea y configura una DEMO primero.</p>';
          return;
        }
        demoOptions.innerHTML = `
          <div class="admin-demo-checklist-heading"><strong>DEMO disponibles</strong><span>Marca una o varias</span></div>
          <div class="admin-demo-checklist">
            ${activeDemos.map(demo => `
              <label class="admin-demo-check">
                <input type="checkbox" name="id_demos" value="${Number(demo.id_demo)}" ${demo.asignada ? 'checked' : ''}>
                <span><strong>${escapeHTML(demo.nombre)}</strong><small>${escapeHTML(demo.descripcion || `DEMO #${demo.id_demo}`)}</small></span>
                <em>${demo.asignada ? 'Asignada' : 'Disponible'}</em>
              </label>`).join('')}
          </div>`;
        saveDemoButton.disabled = false;
      } catch (error) {
        demoOptions.innerHTML = `<div class="admin-error">${escapeHTML(error.message)}</div>`;
      }
    }

    demoClient?.addEventListener('change', () => {
      const userId = Number(demoClient.value);
      const vehicles = activeAssignments.filter(item => Number(item.id_usuario) === userId);
      demoVehicle.innerHTML = vehicles.length
        ? `<option value="">Selecciona un vehículo</option>${vehicles.map(item => `<option value="${Number(item.id_vehiculo)}">${escapeHTML(item.vehiculo || `Vehículo ${item.id_vehiculo}`)} · #${Number(item.id_vehiculo)}</option>`).join('')}`
        : '<option value="">Este cliente no tiene vehículos asignados</option>';
      demoVehicle.disabled = !vehicles.length;
      demoOptions.textContent = vehicles.length
        ? 'Selecciona un vehículo para consultar sus DEMOs.'
        : 'Asigna primero un vehículo a este cliente.';
      saveDemoButton.disabled = true;
    });
    demoVehicle?.addEventListener('change', loadDemoOptions);

    document.getElementById('demo-assignment-form')?.addEventListener('submit', async event => {
      event.preventDefault();
      const userId = Number(demoClient.value);
      const vehicleId = Number(demoVehicle.value);
      const ids = [...demoOptions.querySelectorAll('input[name="id_demos"]:checked')].map(input => Number(input.value));
      if (!userId || !vehicleId) return;
      saveDemoButton.disabled = true;
      demoFeedback.textContent = 'Guardando permisos…';
      try {
        const result = await apiFetch(`/admin/clientes/${userId}/vehiculos/${vehicleId}/demos`, {
          method: 'POST', body: { id_demos: ids },
        });
        demoFeedback.textContent = `Se guardaron ${Number(result.total_demos_asignadas)} DEMO(s) para este cliente.`;
        await loadDemoOptions();
      } catch (error) {
        demoFeedback.textContent = error.message;
        saveDemoButton.disabled = false;
      }
    });

    if (!activeAssignments.length) {
      target.innerHTML = '<p>No hay vehículos asignados a clientes. Primero asigna un vehículo para después seleccionar sus DEMOs.</p>';
      return;
    }

    target.innerHTML = `
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead><tr><th>ID</th><th>Cliente</th><th>Correo</th><th>Vehículo</th><th>Fecha</th><th>Estado</th><th>Acción</th></tr></thead>
          <tbody>${assignments.map(item => {
            const active = item.estado === 'activa' && !item.fecha_revocacion;
            const date = item.fecha_asignacion ? new Date(item.fecha_asignacion).toLocaleDateString('es-MX') : '—';
            return `<tr>
              <td>#${Number(item.id_asignacion)}</td>
              <td><strong>${escapeHTML(item.cliente || '—')}</strong></td>
              <td>${escapeHTML(item.email || '—')}</td>
              <td>${escapeHTML(item.vehiculo || '—')} · #${Number(item.id_vehiculo)}</td>
              <td>${escapeHTML(date)}</td>
              <td><span class="admin-status-pill ${active ? 'is-enabled' : ''}">${active ? 'Activa' : 'Revocada'}</span></td>
              <td>${active ? `<button class="admin-danger" data-revoke="${Number(item.id_asignacion)}" type="button">Revocar</button>` : '—'}</td>
            </tr>`;
          }).join('')}</tbody>
        </table>
      </div>`;

    target.querySelectorAll('[data-revoke]').forEach(button => {
      button.addEventListener('click', async () => {
        const id = Number(button.dataset.revoke);
        if (!confirm(`¿Revocar la asignación ${id}? También se revocarán las DEMOs que tenía asignadas ese cliente en ese vehículo.`)) return;
        button.disabled = true;
        try {
          await apiFetch(`/admin/asignaciones/${id}/revocar`, { method: 'POST', body: {} });
          await loadAssignments();
        } catch (error) {
          alert(error.message);
          button.disabled = false;
        }
      });
    });
  } catch (error) {
    formHost.innerHTML = `<div class="admin-error">${escapeHTML(error.message)}</div>`;
    target.innerHTML = `<div class="admin-error"><strong>No se pudieron consultar las asignaciones.</strong><p>${escapeHTML(error.message)}</p></div>`;
  }
}

function renderHeader(title, description) {
  return `
    <header class="profile-header">
      <div>
        <p>CONTROL IoT · PLATAFORMA</p>
        <h1>${escapeHTML(title)}</h1>
        <span>${escapeHTML(description)}</span>
      </div>
      <button id="logout-button" class="auth-secondary" type="button">Cerrar sesión</button>
    </header>`;
}

async function renderGuest(sessionMinutes = 15) {
  guestExperience?.destroy();
  guestExperience = null;
  authRoot.hidden = false;

  authRoot.innerHTML = `
    ${renderHeader('MODO INVITADO', 'Experiencia temporal de exhibición de vehículos IoT')}
    <section class="guest-hero">
      <div class="guest-hero-copy">
        <p class="guest-overline">YOLO · INTERNET OF THINGS</p>
        <h2>Explora la tecnología en movimiento.</h2>
        <p>Consulta los vehículos disponibles y observa demostraciones automáticas en tiempo real.</p>
        <div class="guest-session-pill"><i class="bi bi-clock-history" aria-hidden="true"></i> Sesión temporal · ${Math.max(1, Number(sessionMinutes) || 15)} minutos</div>
      </div>
      <div class="guest-hero-art" aria-hidden="true"><i class="bi bi-truck-front-fill"></i><span>IoT</span></div>
    </section>
    <section class="guest-catalog-section" aria-labelledby="guest-catalog-title">
      <div class="guest-section-heading">
        <div>
          <p class="guest-overline">CATÁLOGO DISPONIBLE</p>
          <h2 id="guest-catalog-title">Vehículos de exhibición</h2>
          <p>Solo aparecen unidades que administración habilitó para demostraciones.</p>
        </div>
        <button id="guest-refresh" class="auth-secondary" type="button"><i class="bi bi-arrow-clockwise" aria-hidden="true"></i> Actualizar</button>
      </div>
      <p id="guest-feedback" class="guest-feedback" role="status" aria-live="polite">Preparando catálogo…</p>
      <div id="guest-catalog-grid" class="guest-catalog-grid">
        <div class="guest-empty-state"><span class="guest-loader" aria-hidden="true"></span><p>Cargando catálogo…</p></div>
      </div>
    </section>
    <section id="guest-demo-panel" class="guest-progress-panel" hidden aria-live="polite">
      <div class="guest-progress-header">
        <div><p class="guest-overline">SEGUIMIENTO EN TIEMPO REAL</p><h2>Demostración del vehículo</h2></div>
        <span class="guest-ws-chip"><i class="bi bi-broadcast" aria-hidden="true"></i> <span id="guest-ws-status">Desconectado</span></span>
      </div>
      <div class="guest-progress-state">
        <strong id="guest-progress-label">Preparando demostración</strong>
        <span id="guest-progress-text">Esperando secuencia</span>
      </div>
      <div class="guest-progress-track" role="progressbar" aria-label="Avance de la demostración" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">
        <div id="guest-progress-bar"></div>
      </div>
      <p id="guest-progress-detail" class="guest-progress-detail">Los eventos enviados por WSS aparecerán aquí.</p>
      <p class="guest-safety-note"><i class="bi bi-shield-check" aria-hidden="true"></i> El invitado no tiene acceso a controles manuales, comandos ni historial privado.</p>
    </section>
    <footer class="guest-footer">CONTROL IoT · Experiencia de exhibición</footer>`;

  bindLogout();

  try {
    const { GuestExperience } = await import('./guest-experience.js');
    guestExperience = new GuestExperience(authRoot);
    await guestExperience.mount();
  } catch (error) {
    const feedback = document.getElementById('guest-feedback');
    if (feedback) feedback.textContent = `No se pudo cargar la experiencia de invitado: ${error.message}`;
  }
}

function expireGuestSession() {
  guestExpiryTimer = null;
  guestExperience?.destroy();
  guestExperience = null;
  clearLocalSession();
  renderLogin('La sesión temporal de invitado terminó. Inicia sesión nuevamente para continuar.');
}

function renderUserAccessNotice(message, title = 'Tu espacio de usuario') {
  if (appRoot) appRoot.hidden = true;
  authRoot.hidden = false;
  authRoot.innerHTML = `
    <section class="user-access-card">
      <div class="auth-brand">
        <span class="auth-symbol">◈</span>
        <div><p>YOLO · INTERNET OF THINGS</p><h1>CONTROL <span>IoT</span></h1></div>
      </div>
      <p class="admin-eyebrow">PERFIL USUARIO</p>
      <h2>${escapeHTML(title)}</h2>
      <p>${escapeHTML(message)}</p>
      <div class="user-access-details"><strong>${escapeHTML(currentUser?.nombre || currentUser?.email || 'Usuario')}</strong><span>${escapeHTML(currentUser?.email || '')}</span></div>
      <button id="logout-button" class="auth-secondary" type="button">Cerrar sesión</button>
    </section>`;
  bindLogout();
}

async function openUserApplication() {
  try {
    const vehicles = await apiFetch('/auth/me/vehiculos');
    if (!Array.isArray(vehicles) || vehicles.length === 0) {
      renderUserAccessNotice(
        'Tu cuenta está activa, pero todavía no tiene un vehículo asignado. Solicita al administrador que realice la asignación.',
        'Aún no tienes un vehículo asignado'
      );
      return;
    }

    window.__CONTROL_IOT_ALLOWED_VEHICLES__ = vehicles;
    window.__CONTROL_IOT_VEHICLE_ID__ = Number(vehicles[0].id_vehiculo);

    const selector = document.getElementById('vehicle-id');
    if (selector) {
      selector.innerHTML = vehicles.map((vehicle) => `
        <option value="${Number(vehicle.id_vehiculo)}">
          ${escapeHTML(vehicle.nombre || `Vehículo ${vehicle.id_vehiculo}`)} · #${Number(vehicle.id_vehiculo)}
        </option>`).join('');
      selector.value = String(window.__CONTROL_IOT_VEHICLE_ID__);
    }

    if (appRoot) {
      let sessionBar = appRoot.querySelector('.user-session-bar');
      if (!sessionBar) {
        sessionBar = document.createElement('div');
        sessionBar.className = 'user-session-bar';
        appRoot.prepend(sessionBar);
      }
      sessionBar.innerHTML = `
        <div><span class="user-session-mark">◈</span><span><strong>${escapeHTML(currentUser?.nombre || 'Usuario')}</strong><small>PERFIL USUARIO · CONTROL DE VEHÍCULO ASIGNADO</small></span></div>
        <button id="user-logout-button" type="button">Cerrar sesión <span>↗</span></button>`;
      sessionBar.querySelector('#user-logout-button')?.addEventListener('click', logout);
      appRoot.hidden = false;
    }
    authRoot.hidden = true;
    await import('./app.js');
  } catch (error) {
    renderUserAccessNotice(
      `No se pudo consultar tu vehículo asignado. ${error.message}`,
      'No se pudo cargar tu espacio'
    );
  }
}

function bindLogout() {
  document.getElementById('logout-button')?.addEventListener('click', logout);
}

async function logout() {
  stopSessionTimers();
  try { window.__CONTROL_IOT_SHUTDOWN__?.(); } catch { /* cierre local seguro */ }
  window.__CONTROL_IOT_SHUTDOWN__ = undefined;
  guestExperience?.destroy();
  guestExperience = null;

  try {
    await postAuth('logout', {});
  } catch (error) {
    // La limpieza local se mantiene aunque falle la revocación remota.
    console.warn('No se pudo revocar la sesión en el servidor:', error.message);
  }

  clearLocalSession();
  renderLogin('Sesión cerrada.');
}

async function restoreSession() {
  renderLogin('Comprobando sesión activa…');
  try {
    const csrfResponse = await fetch(`${APP_CONFIG.API_BASE_URL}/auth/csrf`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      mode: 'cors',
      credentials: 'include',
      cache: 'no-store',
    });
    const csrfData = await csrfResponse.json().catch(() => ({}));
    if (!csrfResponse.ok || !csrfData.csrf_token) {
      throw new Error('No hay una sesión renovable.');
    }

    csrfToken = csrfData.csrf_token;
    const tokens = await postAuth('refresh', {});
    if (!tokens.access_token) throw new Error('La sesión no pudo renovarse.');

    currentAccessToken = tokens.access_token;
    setAccessToken(tokens.access_token);
    const user = await apiFetch('/auth/me');
    await openSession({
      usuario: user,
      access_token: tokens.access_token,
      expires_in: tokens.expires_in,
      csrf_token: tokens.csrf_token,
    });
  } catch {
    clearLocalSession();
    renderLogin();
  }
}

restoreSession();