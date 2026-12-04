const STORAGE_KEY = "aire_temuco_sim_v1";
const EVENTO_CAMBIO = "aire-temuco-sim-change";
const DURACION_MS = 60 * 60 * 1000; // 1 hora

let notificando = false;

function notificarCambio(activo) {
  if (notificando) return;
  notificando = true;
  try {
    window.dispatchEvent(new CustomEvent(EVENTO_CAMBIO, { detail: { activo } }));
  } finally {
    notificando = false;
  }
}

function leerEstadoCrudo() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY) || localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || typeof data !== "object") return null;
    if (data.expira && Date.now() > Number(data.expira)) {
      sessionStorage.removeItem(STORAGE_KEY);
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return data;
  } catch {
    sessionStorage.removeItem(STORAGE_KEY);
    localStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export function leerModoSimulacion() {
  const estado = leerEstadoCrudo();
  return Boolean(estado?.activo);
}

export function obtenerSeedSimulacion() {
  const estado = leerEstadoCrudo();
  if (estado?.seed != null) {
    return Number(estado.seed);
  }
  return Math.floor(Math.random() * 90000) + 10000;
}

export function activarSimulacion(seedPersonalizada = null) {
  const seed =
    seedPersonalizada != null
      ? Number(seedPersonalizada)
      : Math.floor(Math.random() * 90000) + 10000;
  const payload = JSON.stringify({
    activo: true,
    seed,
    expira: Date.now() + DURACION_MS,
  });
  sessionStorage.setItem(STORAGE_KEY, payload);
  localStorage.setItem(STORAGE_KEY, payload);
  notificarCambio(true);
  return seed;
}

export function limpiarSimulacion() {
  sessionStorage.removeItem(STORAGE_KEY);
  localStorage.removeItem(STORAGE_KEY);
  notificarCambio(false);
}

export function suscribirSimulacion(callback) {
  const handler = (ev) => {
    const activo =
      ev?.detail && typeof ev.detail.activo === "boolean"
        ? ev.detail.activo
        : leerModoSimulacion();
    callback(activo);
  };

  const storageHandler = (ev) => {
    if (!ev.key || ev.key === STORAGE_KEY) {
      callback(leerModoSimulacion());
    }
  };

  window.addEventListener(EVENTO_CAMBIO, handler);
  window.addEventListener("storage", storageHandler);

  return () => {
    window.removeEventListener(EVENTO_CAMBIO, handler);
    window.removeEventListener("storage", storageHandler);
  };
}