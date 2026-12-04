export const BASE = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

export const getToken = () => sessionStorage.getItem("token");

export const getUsuario = () => {
  try {
    const raw = sessionStorage.getItem("usuario");
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

export const setUsuario = (u) => {
  if (u) sessionStorage.setItem("usuario", JSON.stringify(u));
  else sessionStorage.removeItem("usuario");
};

export const setToken = (t, usuario = null) => {
  if (t) {
    sessionStorage.setItem("token", t);
    if (usuario) setUsuario(usuario);
  } else {
    sessionStorage.removeItem("token");
    sessionStorage.removeItem("usuario");
  }
};

export function urlArchivoProtegido(path) {
  const token = getToken();
  const sep = path.includes("?") ? "&" : "?";
  return `${BASE}${path}${token ? `${sep}token=${encodeURIComponent(token)}` : ""}`;
}

export async function get(path) {
  const token = getToken();
  const r = await fetch(BASE + path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (r.status === 401) throw new Error("401");
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || String(r.status));
  return data;
}

export async function postJson(path, body = {}) {
  const token = getToken();
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
  });
  if (r.status === 401) throw new Error("401");
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || String(r.status));
  return data;
}

export async function postForm(path, formData) {
  const token = getToken();
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: formData,
  });
  if (r.status === 401) throw new Error("401");
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || String(r.status));
  return data;
}

export async function postFormBlob(path, formData) {
  const token = getToken();
  const r = await fetch(BASE + path, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: formData,
  });
  if (r.status === 401) throw new Error("401");
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    throw new Error(data.detail || String(r.status));
  }
  return r.blob();
}

export async function del(path) {
  const token = getToken();
  const r = await fetch(BASE + path, {
    method: "DELETE",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (r.status === 401) throw new Error("401");
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || String(r.status));
  return data;
}

export async function login(username, password) {
  const r = await fetch(BASE + "/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || "Usuario o contraseña incorrectos");
  setToken(data.token, data.usuario);
  return data.usuario;
}