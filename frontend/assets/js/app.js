import { createTwinViewer } from './digital-twin/viewer.js';
import { MonitorView } from './ui/monitor-view.js';
import { APP_CONFIG } from './config/app-config.js';
import { HttpClient, getAccessToken } from './api/http-client.js';
import { refreshAccessToken } from './api/auth-session.js';
import { VehicleApi } from './api/vehicle-api.js';
import { CommandApi } from './api/command-api.js';
import { DemoApi } from './api/demo-api.js';
import { HealthApi } from './api/health-api.js';
import { WebSocketClient } from './websocket/websocket-client.js';
import { CommandDispatcher } from './domain/command-dispatcher.js';
import { JoystickController } from './domain/joystick-controller.js';
import { DemoController } from './domain/demo-controller.js';
import { ConnectivityController } from './domain/connectivity-controller.js';
import { activeCommands, findStopCommand, getSecondaryCommands, resolveDirections, } from './domain/command-catalog.js';
import { DashboardView } from './ui/dashboard-view.js';
import { ConnectivityView } from './ui/connectivity-view.js';
import { JoystickView } from './ui/joystick-view.js';
import { ControlsView } from './ui/controls-view.js';
import { DemoView } from './ui/demo-view.js';
import { NotificationsView } from './ui/notifications-view.js';
import { $, setText } from './utils/dom.js';
import { friendlyError } from './utils/errors.js';
import { expectArray, validateCommand } from './utils/validation.js';

const http = new HttpClient(APP_CONFIG.API_BASE_URL, APP_CONFIG.REQUEST_TIMEOUT_MS);
// El primer ID viene de la lista autorizada cargada por el perfil de usuario.
// No se fija el ID 1: puede ser cualquier vehículo asignado en RDS.
let vehicleId = Number(window.__CONTROL_IOT_VEHICLE_ID__) || APP_CONFIG.VEHICLE_ID;
let switchingVehicle = false;
const vehicleApi = new VehicleApi(http, vehicleId);
const commandApi = new CommandApi(http, vehicleId, APP_CONFIG.MOVEMENT_ORIGIN);
const demoApi = new DemoApi(http, vehicleId);
const healthApi = new HealthApi(http, APP_CONFIG.HEALTH_PATH);
const dashboardView = new DashboardView();
const connectivityView = new ConnectivityView();
const notifications = new NotificationsView();
const monitorView = new MonitorView({ http, vehicleId });

let twinViewer;
let twinActive = false;
function bindViews() {
  const tabs = [$('#tab-control'), $('#tab-monitor'), $('#tab-twin')];
  twinViewer = createTwinViewer($('#view-twin'));

  const select = (index) => {
    if (index === 2 && (dispatcher.isBusy() || demoRequests || demoController.isActive() || manualControlActive())) {
      notifications.show('Gemelo digital', 'Suelta los controles y cancela las DEMOS antes de abrir el visor.', 'warning');
      return;
    }
    twinActive = index === 2;
    if (index !== 0) neutralizeBoth();
    if (twinActive) manualControlEnabled = false;
    updateControlAvailability();

    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === index));
      tab.tabIndex = i === index ? 0 : -1;

      document.getElementById(
        tab.getAttribute('aria-controls')
      ).hidden = i !== index;
    });

    if (index === 1) monitorView.refresh();
    if (twinActive) twinViewer.start(); else twinViewer.stop();
  };

  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => select(index));

    tab.addEventListener('keydown', (event) => {
      if (![
        'ArrowLeft',
        'ArrowRight',
        'Home',
        'End',
      ].includes(event.key)) {
        return;
      }

      event.preventDefault();

      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      select(next);
      tabs[next].focus();
    });
  });

  $('#monitor-refresh').addEventListener(
    'click',
    () => monitorView.refresh()
  );
}

let demoRequests = 0;

let apiReady = false;
let rdsReady = false;
let vehicleActive = false;
let espReadyForVehicle = false;
let directionCommands = {};
let stopCommand = null;
let manualControlEnabled = false;
let demoController;
let joystickController;
let joystickView;
let controlsView;
let demoView;

function hasApiControlAccess() {
  return !twinActive && !switchingVehicle
    && apiReady
    && rdsReady
    && vehicleActive
    && espReadyForVehicle;
}

function hasControlAccess() {
  return manualControlEnabled && hasApiControlAccess() && Boolean(stopCommand);
}

function manualControlActive() {
  return joystickController.currentDirection !== 'neutral'
    || controlsView.palaJoystick.currentDirection !== 'neutral';
}

function neutralizeBoth(sendStop = true) {
  joystickView?.forceNeutral({ sendStop });
  controlsView?.palaJoystick?.forceNeutral({ sendStop });
}

function updateControlAvailability() {
  const demoActive = demoController?.isActive() || false;
  const enabled = hasControlAccess() && !demoActive;

  const movementEnabled = enabled
    && Object.values(directionCommands).some(Boolean);

  if (!movementEnabled) {
    joystickView?.forceNeutral();
  }

  joystickController?.setEnabled(movementEnabled);
  joystickView?.setEnabled(movementEnabled);
  controlsView?.setEnabled(enabled);
  controlsView?.setControlPower(manualControlEnabled);

  demoView?.setAvailability({
    enabled: manualControlEnabled && hasApiControlAccess(),
    cancelEnabled: !switchingVehicle && vehicleActive,
    active: demoActive,
  });

  const canStop = !switchingVehicle
    && vehicleActive
    && (Boolean(stopCommand) || demoActive);

  const help = demoActive
    ? 'DETENER prioriza la cancelación de la DEMO activa.'
    : stopCommand
      ? 'DETENER tiene prioridad sobre movimientos pendientes.'
      : 'El catálogo debe contener un comando DETENER activo.';

  controlsView?.setStopEnabled(canStop, help);
}

function showError(title, error) {
  notifications.show(title, friendlyError(error), 'error');
}

function handleCommandState(payload) {
  if (['accepted', 'stopped'].includes(payload.state)) {
    monitorView.refresh();
  }

  if (payload.isStop || payload.state === 'stopping') {
    controlsView?.setStopState(
      payload.state === 'error'
        ? 'error'
        : payload.state === 'stopped'
          ? 'accepted'
          : 'sending'
    );
  } else if (payload.source === 'joystick') {
    joystickView?.setCommandState(payload.state);
  }

  if (payload.state === 'sending') {
    notifications.show(
      'Enviando comando',
      payload.command?.nombre || 'Comando',
      'warning'
    );
  } else if (payload.state === 'accepted') {
    notifications.show(
      'Comando registrado',
      `${payload.response.comando} registrado. Clientes notificados: ${payload.response.clientes_notificados}. La ejecución física no está confirmada.`,
      'success'
    );
  } else if (payload.state === 'stopped') {
    notifications.show(
      'DETENER registrado',
      'La API confirmó el registro de DETENER.',
      'success'
    );
  } else if (payload.state === 'stopping') {
    notifications.show(
      'Prioridad de detención',
      payload.message,
      'warning'
    );
  } else if (payload.state === 'error') {
    showError(
      'No se pudo confirmar el comando',
      payload.error
    );
  }
}

function socketUrl(id) {
  return new URL(
    String(id),
    APP_CONFIG.WS_VEHICLES_URL
  ).href;
}

const websocketClient = new WebSocketClient(socketUrl(vehicleId), {
  getProtocols: () => {
    const token = getAccessToken();
    return token ? ['bearer', token] : [];
  },
  refreshAuth: () => refreshAccessToken(APP_CONFIG.API_BASE_URL),
  reconnectBaseMs: APP_CONFIG.WS_RECONNECT_BASE_MS,
  reconnectMaxMs: APP_CONFIG.WS_RECONNECT_MAX_MS,
  pingIntervalMs: APP_CONFIG.WS_PING_INTERVAL_MS,
  pongTimeoutMs: APP_CONFIG.WS_PONG_TIMEOUT_MS,

  onState: (state) => {
    connectivityController.setWebSocketState(state);
    monitorView.setConnection(state);

    if (state !== 'online') {
      espReadyForVehicle = false;
      updateControlAvailability();
    }

    if (state === 'online') {
      monitorView.refresh();
    }
  },

  onError: () => {
    notifications.show(
      'Problema con WebSocket',
      'Comprueba la conexión WSS y el certificado del servidor.',
      'warning'
    );
  },

  onMessage: handleWebSocketMessage,
});

const connectivityController = new ConnectivityController({
  healthApi,
  websocketClient,
  intervalMs: APP_CONFIG.HEALTH_INTERVAL_MS,

  onState: (state) => {
    connectivityView.render(state);

    if (state.api !== 'checking') {
      apiReady = state.api === 'online';
      rdsReady = state.rds === 'online';
    }

    updateControlAvailability();

    dashboardView.showGlobalAlert(
      state.api === 'offline'
        ? `No se pudo verificar AWS: ${state.healthMessage || 'sin respuesta'}`
        : ''
    );
  },
});

async function runDemoRequest(action) {
  demoRequests += 1;

  try {
    return await action();
  } finally {
    demoRequests -= 1;
  }
}

const dispatcher = new CommandDispatcher({
  commandApi,
  hasAccess: hasControlAccess,
  hasOverrideAccess: hasApiControlAccess,
  hasStopAccess: () => {
    return !switchingVehicle
      && vehicleActive
      && Boolean(stopCommand);
  },
  isDemoActive: () => demoController?.isActive() || false,
  cancelDemo: () => {
    return runDemoRequest(() => demoController.cancel());
  },
  onState: handleCommandState,
});

joystickController = new JoystickController({
  dispatcher,

  onDirection: (direction) => {
    const labels = {
      up: 'Avanzar',
      down: 'Retroceder',
      left: 'Izquierda',
      right: 'Derecha',
      neutral: 'Zona neutral',
    };

    setText(
      $('#joystick-status'),
      `● ${labels[direction] || 'Zona neutral'}`
    );
  },
});

joystickView = new JoystickView({
  joystickController,
});

controlsView = new ControlsView({
  dispatcher,

  onToggleControl: async (powerCommand) => {

  if (!powerCommand) {
    notifications.show(
      'Comando no disponible',
      'No se encontró ENCENDIDO en el catálogo.',
      'error'
    );
    return;
  }

  if (!hasApiControlAccess()) {
    notifications.show(
      'Sin conexión',
      'Verifica que la API, RDS y el vehículo estén disponibles.',
      'error'
    );
    return;
  }

  if (dispatcher.isBusy() || manualControlActive()) {
    notifications.show(
      'Control ocupado',
      'Suelta las palancas y espera a que termine la orden.',
      'warning'
    );
    return;
  }

  const encender = !manualControlEnabled;

  try {

    // Si se va a apagar, primero detener los movimientos.
    if (!encender) {
      neutralizeBoth(false);
      await dispatcher.stop();
    }

    notifications.show(
      encender ? 'Encendiendo vehículo' : 'Apagando vehículo',
      'Enviando comando ENCENDIDO al servidor.',
      'warning'
    );

    const response = await dispatcher.send(powerCommand, {
      source: 'power',
      allowWhenDisabled: true,
    });

    if (response?.ignored) {
      throw new Error('El servidor no procesó el comando.');
    }

    // Actualizar el estado después de recibir respuesta.
    manualControlEnabled = encender;

    updateControlAvailability();

    notifications.show(
      encender ? 'Vehículo encendido' : 'Vehículo apagado',
      'El servidor aceptó el comando ENCENDIDO.',
      'success'
    );

  } catch (error) {

    showError('No se pudo cambiar el estado del vehículo', error);

    updateControlAvailability();
  }
},

  onCommand: async (command, button) => {
    controlsView.setButtonState(button, 'sending');

    try {
      const result = await dispatcher.send(command, {
        source: 'button',
      });

      controlsView.setButtonState(
        button,
        result?.ignored ? 'normal' : 'accepted'
      );
    } catch (error) {
      controlsView.setButtonState(button, 'error');
      showError('Acción no enviada', error);
    }
  },

  onStop: async () => {
    neutralizeBoth(false);
    controlsView.setStopState('sending');

    try {
      await dispatcher.stop();
      controlsView.setStopState('accepted');
    } catch (error) {
      controlsView.setStopState('error');
      showError('No se pudo detener', error);
    }
  },
});

function createDemoController() {
  return new DemoController({
    demoApi,
    hasAccess: hasApiControlAccess,

    hasCancelAccess: () => {
      return !switchingVehicle && vehicleActive;
    },

    onState: (payload) => {
      demoView?.renderState(payload);

      if (payload.state === 'error') {
        controlsView?.setStopState('error');
      }

      if (payload.state === 'cancelled') {
        controlsView?.setStopState('accepted');
      }

      updateControlAvailability();

      const messages = {
        starting: [
          'Iniciando DEMO',
          'Solicitud enviada al servidor.',
          'warning',
        ],
        accepted: [
          'DEMO aceptada',
          'Esperando eventos de avance por WSS.',
          'success',
        ],
        uncertain: [
          'Resultado incierto',
          'No repitas el inicio. Puedes intentar cancelar la DEMO.',
          'warning',
        ],
        finished: [
          'DEMO finalizada',
          'El servidor notificó demo_fin.',
          'success',
        ],
        cancelled: [
          'DEMO cancelada',
          'El servidor confirmó la cancelación.',
          'warning',
        ],
      };

      if (messages[payload.state]) {
        notifications.show(...messages[payload.state]);
      }

      if (payload.state === 'step') {
        notifications.show(
          'Movimiento de DEMO',
          `${payload.message.comando} · paso ${payload.currentOrder} de ${payload.total || '?'}.`,
          'neutral'
        );
      }

      if (payload.state === 'error') {
        notifications.show(
          'Error en DEMO',
          payload.message?.mensaje || friendlyError(payload.error),
          'error'
        );
      }
    },
  });
}

demoController = createDemoController();

demoView = new DemoView({
  onSelect: (id) => {
    demoController.select(id);
    updateControlAvailability();
  },

  onStart: async () => {
    if (manualControlActive() || dispatcher.isBusy()) {
      notifications.show(
        'Control ocupado',
        'Suelta ambas palancas y espera la orden pendiente.',
        'warning'
      );
      return;
    }

    try {
      await runDemoRequest(() => demoController.start());
    } catch (error) {
      showError('No se pudo iniciar la DEMO', error);
    }
  },

  onCancel: async () => {
    try {
      if (
        !demoController.isActive()
        && (manualControlActive() || dispatcher.isBusy())
      ) {
        neutralizeBoth(false);
        await dispatcher.stop();
      }

      await runDemoRequest(() => demoController.cancel());
    } catch (error) {
      showError('No se pudo cancelar la DEMO', error);
    }
  },
});

function handleWebSocketMessage(message) {
  if (!message || typeof message.tipo !== 'string') {
    return;
  }

  if (
    message.id_vehiculo != null
    && Number(message.id_vehiculo) !== Number(vehicleId)
  ) {
    return;
  }

  if (message.tipo === 'dispositivo_configurando') {
    espReadyForVehicle = false;
    setText($('#vehicle-feedback'), `Configurando ESP8266 para el vehículo #${vehicleId}…`);
    updateControlAvailability();
    return;
  }

  if (message.tipo === 'dispositivo_offline') {
    espReadyForVehicle = false;
    setText($('#vehicle-feedback'), 'El ESP8266 no está conectado al servidor. El control permanece bloqueado.');
    updateControlAvailability();
    return;
  }

  if (message.tipo === 'dispositivo_desvinculado') {
    espReadyForVehicle = false;
    setText($('#vehicle-feedback'), `La única placa ESP8266 fue cambiada al vehículo #${message.nuevo_id_vehiculo}.`);
    updateControlAvailability();
    return;
  }

  if (message.tipo === 'dispositivo_listo') {
    espReadyForVehicle = true;
    setText($('#vehicle-feedback'), `ESP8266 conectado y listo para el vehículo #${vehicleId}.`);
    notifications.show(
      'Vehículo conectado',
      `El ESP8266 recibió y confirmó el ID ${vehicleId}.`,
      'success'
    );
    updateControlAvailability();
    return;
  }

  monitorView.handleEvent(message);
  demoController.handleEvent(message);

  if (message.tipo === 'estado_inicial') {
    dashboardView.setPhysicalState();

    if (message.comando) {
      notifications.show(
        'Estado inicial recibido',
        `Último comando registrado: ${message.comando}.`,
        'neutral'
      );
    }
  } else if (message.tipo === 'movimiento') {
    notifications.show(
      'Evento de movimiento',
      `${message.comando || 'Comando'} · vehículo ${message.id_vehiculo}. WSS no confirma ejecución física.`,
      'success'
    );
  } else if (message.tipo === 'error') {
    notifications.show(
      'Error reportado por WSS',
      message.mensaje || 'Error del servidor.',
      'error'
    );
  }
}

async function loadInitialData() {
  const [
    vehicleResult,
    commandsResult,
    demosResult,
  ] = await Promise.allSettled([
    vehicleApi.getVehicle(),
    commandApi.getCommands(),
    demoController.load(),
  ]);

  vehicleActive = false;

  if (vehicleResult.status === 'fulfilled') {
    vehicleActive = vehicleResult.value.activo === true;
    dashboardView.renderVehicle(vehicleResult.value);
  } else {
    dashboardView.showGlobalAlert(
      `No se pudo consultar el vehículo: ${friendlyError(vehicleResult.reason)}`
    );

    setText($('#vehicle-name'), 'Carrito no disponible');

    setText(
      $('#vehicle-feedback'),
      friendlyError(vehicleResult.reason)
    );
  }

  try {
    if (commandsResult.status === 'rejected') {
      throw commandsResult.reason;
    }

    const catalog = activeCommands(
      expectArray(commandsResult.value, 'comandos')
        .filter(validateCommand)
    );

    directionCommands = resolveDirections(catalog);
    stopCommand = findStopCommand(catalog);

    dispatcher.setStopCommand(stopCommand);
    joystickController.setCatalog(directionCommands);
    joystickView.renderAvailability(directionCommands);
    controlsView.render(getSecondaryCommands(catalog));

    if (!stopCommand) {
      notifications.show(
        'Falta DETENER',
        'El catálogo debe incluir DETENER para habilitar movimientos manuales.',
        'warning'
      );
    }
  } catch (error) {
    directionCommands = {};
    stopCommand = null;

    dispatcher.setStopCommand(null);
    joystickController.setCatalog({});
    joystickView.renderAvailability({});
    controlsView.render([]);

    showError('No se pudo cargar el catálogo', error);
  }

  if (demosResult.status === 'fulfilled') {
    demoView.renderDemos(demoController.demos);
    demoView.setSelected(demoController.selectedId);

    if (!demoController.isActive()) {
      demoView.renderState({ state: 'idle' });
    }
  } else {
    demoView.renderDemos([]);

    showError(
      'No se pudieron cargar las DEMO',
      demosResult.reason
    );
  }

  updateControlAvailability();
}

function bindVehicleSelection() {
  const input = $('#vehicle-id');
  const submit = $('#vehicle-submit');
  const feedback = $('#vehicle-feedback');

  const allowedVehicles = Array.isArray(window.__CONTROL_IOT_ALLOWED_VEHICLES__)
    ? window.__CONTROL_IOT_ALLOWED_VEHICLES__
    : null;

  if (allowedVehicles) {
    input.replaceChildren(...allowedVehicles.map((vehicle) => {
      const option = document.createElement('option');
      option.value = String(Number(vehicle.id_vehiculo));
      option.textContent = `${vehicle.nombre || `Vehículo ${vehicle.id_vehiculo}`} · #${Number(vehicle.id_vehiculo)}`;
      return option;
    }));
  }

  input.value = String(vehicleId);
  // Con una sola unidad asignada, el selector queda bloqueado,
  // pero el botón Conectar debe seguir habilitado para configurar el ESP8266.
  const hasAssignedVehicle = !allowedVehicles || allowedVehicles.length > 0;
  const canChangeVehicle = !allowedVehicles || allowedVehicles.length > 1;

  input.disabled = !canChangeVehicle;
  submit.disabled = !hasAssignedVehicle;

  $('#vehicle-form').addEventListener('submit', async (event) => {
    event.preventDefault();

    const id = Number(input.value);

    if (
      switchingVehicle
      || !Number.isSafeInteger(id)
      || id < 1
      || (allowedVehicles && !allowedVehicles.some((vehicle) => Number(vehicle.id_vehiculo) === id))
    ) {
      return;
    }

    if (
      dispatcher.isBusy()
      || demoRequests
      || demoController.isActive()
      || manualControlActive()
    ) {
      setText(
        feedback,
        'Suelta ambas palancas, cancela la DEMO y espera las órdenes pendientes.'
      );
      return;
    }

    switchingVehicle = true;
    input.disabled = true;
    submit.disabled = true;

    neutralizeBoth(false);

    vehicleActive = false;
    espReadyForVehicle = false;
    manualControlEnabled = false;
    directionCommands = {};
    stopCommand = null;

    dispatcher.resetVehicle();
    joystickController.setCatalog({});
    joystickView.renderAvailability({});
    controlsView.render([]);
    controlsView.setStopState('idle');

    demoController = createDemoController();

    demoView.renderDemos([]);
    demoView.renderState({ state: 'idle' });

    updateControlAvailability();
    websocketClient.stop();

    vehicleId = id;
    monitorView.setVehicle(id);
    vehicleApi.vehicleId = id;
    commandApi.vehicleId = id;
    demoApi.vehicleId = id;

    websocketClient.url = socketUrl(id);

    setText($('#vehicle-name'), 'Consultando carrito…');
    setText($('#vehicle-meta'), `ID ${id}`);
    setText(feedback, `Consultando carrito ${id}…`);

    try {
      await loadInitialData();

      if (vehicleActive) {
        websocketClient.start();
        setText(feedback, `Solicitando al ESP8266 el cambio al vehículo #${id}…`);
      } else if (
        $('#vehicle-name').textContent !== 'Carrito no disponible'
      ) {
        setText(feedback, `El carrito ${id} está inactivo.`);
      }
    } catch (error) {
      vehicleActive = false;
      setText(feedback, friendlyError(error));
    } finally {
      switchingVehicle = false;
      input.disabled = !canChangeVehicle;
      submit.disabled = !hasAssignedVehicle;

      updateControlAvailability();
    }
  });
}

async function init() {
  window.__CONTROL_IOT_SHUTDOWN__ = () => {
    neutralizeBoth();
    websocketClient.stop();
    twinViewer?.destroy();
  };

  bindViews();
  monitorView.refresh();

  window.addEventListener('pagehide', () => {
    neutralizeBoth();
  });

  connectivityController.start();

  setText($('#vehicle-meta'), `ID ${vehicleId}`);

  try {
    await loadInitialData();
  } finally {
    bindVehicleSelection();
  }

  if (
    location.protocol === 'https:'
    && !APP_CONFIG.API_BASE_URL.startsWith('https://')
  ) {
    notifications.show(
      'Configuración HTTPS requerida',
      'La API debe usar HTTPS desde GitHub Pages.',
      'error'
    );
  }
}

init().catch((error) => {
  dashboardView.showGlobalAlert(
    `Error al iniciar: ${friendlyError(error)}`
  );

  showError('No se pudo iniciar la aplicación', error);
});
