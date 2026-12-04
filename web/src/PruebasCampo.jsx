import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  del,
  get,
  getToken,
  getUsuario,
  postForm,
  postFormBlob,
  postJson,
  setToken,
  setUsuario,
  urlArchivoProtegido,
} from "./api";
import "./Admin.css";

const COLORES_TRAYECTORIA = ["#0f766e", "#7c3aed", "#0284c7", "#d97706", "#db2777"];

const ETIQUETAS_ROL = {
  admin: "Administrador",
  investigador: "Investigador",
  evaluador: "Evaluador (Solo lectura)",
};

function colorRssi(rssi) {
  if (rssi == null) return "#6b7280";
  if (rssi > -85) return "#16a34a";
  if (rssi > -95) return "#65a30d";
  if (rssi > -102) return "#eab308";
  return "#dc2626";
}

function extraerHoraCorta(ts) {
  if (!ts) return "";
  const parteHora = ts.includes(" ") ? ts.split(" ")[1] : ts;
  return parteHora.slice(0, 5);
}

function MapaRutas({ rutas, esPreview = false }) {
  const contenedorRef = useRef(null);
  const mapaRef = useRef(null);
  const capaRef = useRef(null);

  useEffect(() => {
    if (!contenedorRef.current || mapaRef.current) return;

    const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "© OpenStreetMap",
    });

    const satelite = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { maxZoom: 19, attribution: "© Esri" }
    );

    const mapa = L.map(contenedorRef.current, {
      center: [-38.712, -72.548],
      zoom: 14,
      layers: [osm],
      zoomAnimation: false,
      fadeAnimation: false,
    });

    L.control.layers({ Calles: osm, Satélite: satelite }, null, { position: "topright" }).addTo(mapa);
    capaRef.current = L.layerGroup().addTo(mapa);
    mapaRef.current = mapa;

    const timer = setTimeout(() => mapa.invalidateSize(), 120);

    return () => {
      clearTimeout(timer);
      mapa.off();
      mapa.remove();
      mapaRef.current = null;
      capaRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!mapaRef.current || !capaRef.current) return;
    const capa = capaRef.current;
    capa.clearLayers();

    if (!rutas || rutas.length === 0) return;

    const bounds = [];

    const receptoresDibujados = new Set();
    rutas.forEach((r) => {
      if (r.casa_lat == null || r.casa_lon == null) return;
      const claveCoord = `${Number(r.casa_lat).toFixed(5)},${Number(r.casa_lon).toFixed(5)}`;
      if (receptoresDibujados.has(claveCoord)) return;
      receptoresDibujados.add(claveCoord);

      const rutasMismoReceptor = rutas.filter(
        (x) =>
          x.casa_lat != null &&
          x.casa_lon != null &&
          `${Number(x.casa_lat).toFixed(5)},${Number(x.casa_lon).toFixed(5)}` === claveCoord
      );
      const maxDistReceptor = rutasMismoReceptor.reduce((acc, x) => {
        const maxPts = (x.puntos || []).reduce((m, p) => Math.max(m, Number(p.distancia_m || 0)), 0);
        return Math.max(acc, maxPts, Number(x.distancia_max_m || 0));
      }, 200);

      const limiteAnillos = Math.ceil(Math.max(200, maxDistReceptor) / 200) * 200;
      for (let rad = 200; rad <= limiteAnillos; rad += 200) {
        L.circle([r.casa_lat, r.casa_lon], {
          radius: rad,
          color: "#2563eb",
          weight: 1.2,
          dashArray: "5, 5",
          fill: false,
          interactive: false,
        }).addTo(capa);
      }

      L.circleMarker([r.casa_lat, r.casa_lon], {
        radius: 9,
        color: "#1e3a8a",
        weight: 2.5,
        fillColor: "#3b82f6",
        fillOpacity: 0.95,
      })
        .bindPopup(
          `<strong>Receptor ${r.nodo_id || "N01"}</strong><br>${r.nodo_nombre || r.nombre}<br>` +
            `<small>${Number(r.casa_lat).toFixed(5)}, ${Number(r.casa_lon).toFixed(5)}</small>`
        )
        .addTo(capa);

      bounds.push([r.casa_lat, r.casa_lon]);
    });

    rutas.forEach((ruta, idxRuta) => {
      const pts = ruta.puntos || [];
      if (pts.length === 0) return;

      const colorLinea = COLORES_TRAYECTORIA[idxRuta % COLORES_TRAYECTORIA.length];

      const coords = pts.map((p) => [p.lat, p.lon]);
      L.polyline(coords, {
        color: colorLinea,
        weight: 3,
        opacity: 0.78,
      }).addTo(capa);

      const inicio = pts[0];
      L.circleMarker([inicio.lat, inicio.lon], {
        radius: 7,
        color: colorLinea,
        weight: 2.5,
        fillColor: "#f8fafc",
        fillOpacity: 1,
      })
        .bindPopup(
          `<strong>Inicio: ${ruta.nombre}</strong><br>Nodo: ${ruta.nodo_id || "N01"} · Hora: ${inicio.t}<br>Distancia: ${inicio.distancia_m} m`
        )
        .addTo(capa);

      pts.forEach((p) => {
        bounds.push([p.lat, p.lon]);
        const c = colorRssi(p.rssi);

        if (p.lost_before >= 2) {
          L.circleMarker([p.lat, p.lon], {
            radius: 9,
            color: "#991b1b",
            weight: 1.5,
            fillColor: "#ef4444",
            fillOpacity: 0.3,
            interactive: false,
          }).addTo(capa);
        }

        L.circleMarker([p.lat, p.lon], {
          radius: 5,
          color: "#111827",
          weight: 0.6,
          fillColor: c,
          fillOpacity: 0.92,
        })
          .bindPopup(
            `<strong>${ruta.nombre}</strong> (${ruta.nodo_id || "N01"})<br>` +
              `SEQ: <b>${p.seq}</b> · Hora: ${p.t}<br>` +
              `RSSI: <b>${p.rssi != null ? `${p.rssi} dBm` : "Sin lectura"}</b><br>` +
              `Distancia: <b>${p.distancia_m} m</b>` +
              (p.lost_before > 0 ? `<br><span style="color:#dc2626">Perdidos previos: ${p.lost_before}</span>` : "")
          )
          .addTo(capa);
      });
    });

    if (bounds.length > 0) {
      mapaRef.current.fitBounds(bounds, { padding: [28, 28], maxZoom: 17 });
    }
  }, [rutas]);

  return (
    <div>
      <div ref={contenedorRef} className={`pc-mapa-canvas ${esPreview ? "preview" : ""}`} />

      <div className="pc-leyendas-wrap">
        {rutas.length > 1 && (
          <div className="pc-leyenda-fila">
            <span className="pc-leyenda-titulo">Trayectorias visibles:</span>
            {rutas.map((r, idx) => (
              <span key={r.id} className="pc-leyenda-item">
                <i
                  className="pc-linea-ruta"
                  style={{ background: COLORES_TRAYECTORIA[idx % COLORES_TRAYECTORIA.length] }}
                />
                [{r.nodo_id || "N01"}] {r.nombre} ({extraerHoraCorta(r.inicio_ts)}–{extraerHoraCorta(r.fin_ts)})
              </span>
            ))}
          </div>
        )}

        <div className="pc-leyenda-fila">
          <span className="pc-leyenda-titulo">Señal RSSI:</span>
          <span className="pc-leyenda-item">
            <i className="pc-dot-rssi" style={{ background: "#16a34a" }} />
            &gt; -85 dBm (Excelente)
          </span>
          <span className="pc-leyenda-item">
            <i className="pc-dot-rssi" style={{ background: "#65a30d" }} />
            -85 a -95 dBm (Buena)
          </span>
          <span className="pc-leyenda-item">
            <i className="pc-dot-rssi" style={{ background: "#eab308" }} />
            -95 a -102 dBm (Media)
          </span>
          <span className="pc-leyenda-item">
            <i className="pc-dot-rssi" style={{ background: "#dc2626" }} />
            ≤ -102 dBm (Límite)
          </span>
          <span className="pc-leyenda-item">
            <i
              className="pc-dot-rssi"
              style={{ border: "2px solid #991b1b", background: "rgba(239,68,68,0.3)" }}
            />
            Ráfaga pérdida (≥2 paq.)
          </span>
          <span className="pc-leyenda-item">
            <i
              className="pc-dot-rssi"
              style={{ background: "#3b82f6", border: "2px solid #1e3a8a" }}
            />
            Receptor
          </span>
        </div>
      </div>
    </div>
  );
}

function ModalAgregarRuta({ abierto, onCerrar, onCreada, onUnauthorized, esAdmin }) {
  const [nodoId, setNodoId] = useState("N01");
  const [nodoNombre, setNodoNombre] = useState("Gateway Base Temuco");
  const [receptorLat, setReceptorLat] = useState("-38.707155");
  const [receptorLon, setReceptorLon] = useState("-72.545690");
  const [archivoGps, setArchivoGps] = useState(null);
  const [archivoNodo, setArchivoNodo] = useState(null);
  const [nombreRuta, setNombreRuta] = useState("");
  const [notas, setNotas] = useState("");
  const [fotos, setFotos] = useState([]);

  const [procesando, setProcesando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [error, setError] = useState(null);
  const [previewTicket, setPreviewTicket] = useState(null);

  if (!abierto) return null;

  const limpiarYcerrar = () => {
    if (procesando || confirmando) return;
    setPreviewTicket(null);
    setError(null);
    onCerrar();
  };

  const agregarFotosSeleccionadas = (fileList) => {
    const nuevas = Array.from(fileList || []);
    if (nuevas.length === 0) return;
    setFotos((prev) => [...prev, ...nuevas]);
  };

  const quitarFotoSeleccionada = (idx) => {
    setFotos((prev) => prev.filter((_, i) => i !== idx));
  };

  const generarPrevisualizacion = async (e) => {
    e.preventDefault();
    if (!archivoGps) {
      setError("Selecciona un archivo GPS (.gpx o .csv).");
      return;
    }
    setProcesando(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("archivo_gps", archivoGps);
      fd.append("nodo_id", nodoId);
      fd.append("nodo_nombre", nodoNombre);
      fd.append("receptor_lat", receptorLat);
      fd.append("receptor_lon", receptorLon);
      fd.append("nombre_ruta", nombreRuta);
      fd.append("notas", notas);
      if (archivoNodo) fd.append("archivo_nodo", archivoNodo);
      for (const f of fotos) {
        fd.append("fotos", f);
      }

      const res = await postForm("/api/admin/pruebas/previsualizar-ticket", fd);
      setPreviewTicket(res);
    } catch (err) {
      if (err.message === "401") onUnauthorized();
      else setError(err.message);
    } finally {
      setProcesando(false);
    }
  };

  const confirmarPublicacion = async () => {
    if (!previewTicket) return;
    setConfirmando(true);
    setError(null);
    try {
      const res = await postJson(`/api/admin/pruebas/tickets/${previewTicket.ticket_id}/confirmar`);
      setPreviewTicket(null);
      setArchivoGps(null);
      setArchivoNodo(null);
      setNombreRuta("");
      setNotas("");
      setFotos([]);
      onCreada(res);
    } catch (err) {
      if (err.message === "401") onUnauthorized();
      else setError(err.message);
    } finally {
      setConfirmando(false);
    }
  };

  return (
    <div className="pc-modal-overlay" onClick={limpiarYcerrar}>
      <div
        className={`tarjeta pc-modal-box ${previewTicket ? "amplio" : ""}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="tarjeta-cabecera">
          <h3>
            {previewTicket
              ? `Ticket de Requerimiento ${previewTicket.codigo_ticket}`
              : "Nueva ruta de prueba · Nodo y auditoría IA"}
          </h3>
          <button
            type="button"
            className="btn-icono"
            disabled={procesando || confirmando}
            onClick={limpiarYcerrar}
            title="Cerrar"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
        </div>

        {!previewTicket ? (
          <form onSubmit={generarPrevisualizacion} className="pc-form">
            <p className="nota" style={{ margin: 0 }}>
              Indica la identificación y coordenadas exactas del receptor LoRa usado en la medición. La ruta quedará
              asociada a tu cuenta para que puedas gestionar sus fotografías.
            </p>

            <div className="pc-form-grid-1-2">
              <div className="pc-campo">
                <label htmlFor="modal-nodo-id">ID del Nodo *</label>
                <input
                  id="modal-nodo-id"
                  className="pc-input"
                  type="text"
                  placeholder="Ej: N01 o N02"
                  value={nodoId}
                  required
                  disabled={procesando}
                  onChange={(e) => setNodoId(e.target.value)}
                />
              </div>
              <div className="pc-campo">
                <label htmlFor="modal-nodo-nombre">Nombre / Ubicación del Nodo *</label>
                <input
                  id="modal-nodo-nombre"
                  className="pc-input"
                  type="text"
                  placeholder="Ej: Gateway Techo UCT / Nodo Móvil"
                  value={nodoNombre}
                  required
                  disabled={procesando}
                  onChange={(e) => setNodoNombre(e.target.value)}
                />
              </div>
            </div>

            <div className="pc-form-grid-2">
              <div className="pc-campo">
                <label htmlFor="modal-lat">Latitud del receptor *</label>
                <input
                  id="modal-lat"
                  className="pc-input"
                  type="number"
                  step="any"
                  placeholder="-38.707155"
                  value={receptorLat}
                  required
                  disabled={procesando}
                  onChange={(e) => setReceptorLat(e.target.value)}
                />
              </div>
              <div className="pc-campo">
                <label htmlFor="modal-lon">Longitud del receptor *</label>
                <input
                  id="modal-lon"
                  className="pc-input"
                  type="number"
                  step="any"
                  placeholder="-72.545690"
                  value={receptorLon}
                  required
                  disabled={procesando}
                  onChange={(e) => setReceptorLon(e.target.value)}
                />
              </div>
            </div>

            <div className="pc-form-grid-2">
              <div className="pc-campo">
                <label htmlFor="modal-gps">Archivo GPS (.gpx o .csv) *</label>
                <input
                  id="modal-gps"
                  className="pc-input-file"
                  type="file"
                  accept=".gpx,.csv"
                  required={!archivoGps}
                  disabled={procesando}
                  onChange={(e) => setArchivoGps(e.target.files?.[0] || archivoGps)}
                />
                {archivoGps && (
                  <small className="nota">
                    Seleccionado: <strong>{archivoGps.name}</strong>
                  </small>
                )}
              </div>

              <div className="pc-campo">
                <label htmlFor="modal-logs">Logs locales del nodo (.csv / .json)</label>
                <input
                  id="modal-logs"
                  className="pc-input-file"
                  type="file"
                  accept=".csv,.json"
                  disabled={procesando}
                  onChange={(e) => setArchivoNodo(e.target.files?.[0] || null)}
                />
                <small className="nota">Opcional si el nodo transmitió en vivo a la BD.</small>
              </div>
            </div>

            <div className="pc-campo">
              <label htmlFor="modal-nombre-ruta">Nombre de la ruta (opcional)</label>
              <input
                id="modal-nombre-ruta"
                className="pc-input"
                type="text"
                placeholder="Ej: Trayecto Campus San Juan Pablo II — Centro"
                value={nombreRuta}
                disabled={procesando}
                onChange={(e) => setNombreRuta(e.target.value)}
              />
            </div>

            <div className="pc-campo">
              <label htmlFor="modal-notas">Notas técnicas (antena, SF, potencia, altura)</label>
              <textarea
                id="modal-notas"
                className="pc-textarea"
                rows={2}
                placeholder="Ej: SF9, BW 125 kHz, antena omnidireccional 5 dBi a 4 m de altura..."
                value={notas}
                disabled={procesando}
                onChange={(e) => setNotas(e.target.value)}
              />
            </div>

            <div className="pc-campo">
              <label htmlFor="modal-fotos">Fotos de terreno de esta ruta (opcional)</label>
              <input
                id="modal-fotos"
                className="pc-input-file"
                type="file"
                accept="image/png,image/jpeg,image/webp"
                multiple
                disabled={procesando}
                onChange={(e) => {
                  agregarFotosSeleccionadas(e.target.files);
                  e.target.value = "";
                }}
              />
              {fotos.length > 0 && (
                <div className="pc-fotos-chips">
                  {fotos.map((f, idx) => (
                    <span key={`${f.name}-${idx}`} className="pc-foto-chip">
                      <span>{f.name}</span>
                      <button
                        type="button"
                        onClick={() => quitarFotoSeleccionada(idx)}
                        disabled={procesando}
                        title="Quitar foto"
                      >
                        ✕
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {error && <p className="aviso" style={{ margin: 0 }}>{error}</p>}

            <div className="pc-modal-footer">
              <button type="button" className="btn-accion-header" disabled={procesando} onClick={limpiarYcerrar}>
                Cancelar
              </button>
              <button
                type="submit"
                className="btn-accion-header btn-primario"
                disabled={procesando}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="8"></circle>
                  <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
                </svg>
                {procesando ? "Auditando con IA..." : "Previsualizar y auditar con IA"}
              </button>
            </div>
          </form>
        ) : (
          <div className="pc-form">
            <div className={`pc-dictamen-box ${previewTicket.estado_ia}`}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <strong>Dictamen Auditoría IA:</strong>
                  <span className={`pc-ia-badge ${previewTicket.estado_ia}`}>{previewTicket.estado_ia}</span>
                </div>
                <small className="nota">Motor: {previewTicket.diagnostico?.motor}</small>
              </div>
              <p style={{ margin: "0.55rem 0" }}>{previewTicket.diagnostico?.resumen}</p>
              {Array.isArray(previewTicket.diagnostico?.hallazgos) && (
                <ul style={{ margin: "0.4rem 0", paddingLeft: "1.25rem", fontSize: "0.88rem" }}>
                  {previewTicket.diagnostico.hallazgos.map((h, i) => (
                    <li key={i}>{h}</li>
                  ))}
                </ul>
              )}
              <div style={{ fontSize: "0.86rem", marginTop: "0.4rem" }}>
                <strong>Recomendación:</strong> {previewTicket.diagnostico?.recomendacion}
              </div>
            </div>

            <div className="datos" style={{ marginBottom: 0 }}>
              <div className="dato">
                <span className="dato-valor">{previewTicket.ruta_preview.nodo_id}</span>
                <span className="dato-etiqueta">{previewTicket.ruta_preview.nodo_nombre}</span>
              </div>
              <div className="dato">
                <span className="dato-valor">{previewTicket.ruta_preview.paquetes_con_gps}</span>
                <span className="dato-etiqueta">Puntos GPS cruzados</span>
              </div>
              <div className="dato">
                <span className="dato-valor">
                  {previewTicket.ruta_preview.pdr_pct}
                  <small> %</small>
                </span>
                <span className="dato-etiqueta">Tasa de entrega (PDR)</span>
              </div>
              <div className="dato">
                <span className="dato-valor">
                  {previewTicket.ruta_preview.distancia_max_m}
                  <small> m</small>
                </span>
                <span className="dato-etiqueta">Alcance máximo</span>
              </div>
            </div>

            <div className="nota">
              Fotos adjuntas para esta ruta: <strong>{fotos.length}</strong> (puedes volver a «Editar datos y fotos» si deseas modificarlas antes de publicar).
            </div>

            <MapaRutas rutas={[previewTicket.ruta_preview]} esPreview />

            {error && <p className="aviso" style={{ margin: 0 }}>{error}</p>}

            <div className="pc-modal-footer espaciado">
              <button
                type="button"
                className="btn-accion-header"
                disabled={confirmando}
                onClick={() => setPreviewTicket(null)}
              >
                ← Editar datos y fotos
              </button>

              <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                {!previewTicket.puede_confirmar_directo && previewTicket.estado_ia === "OBSERVACIONES" && !esAdmin && (
                  <span className="nota">
                    Ticket guardado como <strong>PENDIENTE</strong> para revisión del administrador.
                  </span>
                )}

                {previewTicket.puede_confirmar_directo ? (
                  <button
                    type="button"
                    className="btn-accion-header btn-exito"
                    disabled={confirmando}
                    onClick={confirmarPublicacion}
                  >
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                      <polyline points="20 6 9 17 4 12"></polyline>
                    </svg>
                    {confirmando ? "Publicando ruta..." : "Confirmar y publicar ruta"}
                  </button>
                ) : (
                  <button type="button" className="btn-accion-header" onClick={limpiarYcerrar}>
                    Cerrar
                  </button>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function PruebasCampo() {
  const [auth, setAuth] = useState(!!getToken());
  const [usuario, setUsuarioState] = useState(() => getUsuario());
  const [darkMode, setDarkMode] = useState(() => localStorage.getItem("theme") === "dark");

  const [fechas, setFechas] = useState([]);
  const [fechaSeleccionada, setFechaSeleccionada] = useState("");
  const [datosDia, setDatosDia] = useState({ fecha: "", rutas: [], imagenes: [] });
  const [tickets, setTickets] = useState([]);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState(null);

  const [mostrarFiltros, setMostrarFiltros] = useState(false);
  const [rutaIdSeleccionada, setRutaIdSeleccionada] = useState("todas");
  const [horaInicio, setHoraInicio] = useState("");
  const [horaFin, setHoraFin] = useState("");

  const [modalAbierto, setModalAbierto] = useState(false);
  const [imagenAmpliada, setImagenAmpliada] = useState(null);
  const [subiendoFotoId, setSubiendoFotoId] = useState(null);
  const [dividiendo, setDividiendo] = useState(false);
  const [msgDivision, setMsgDivision] = useState(null);

  useEffect(() => {
    if (darkMode) {
      document.body.classList.add("dark-mode");
      localStorage.setItem("theme", "dark");
    } else {
      document.body.classList.remove("dark-mode");
      localStorage.setItem("theme", "light");
    }
  }, [darkMode]);

  const salir = useCallback(() => {
    setToken(null);
    setUsuarioState(null);
    setAuth(false);
  }, []);

  useEffect(() => {
    if (auth && !usuario) {
      get("/api/admin/me")
        .then((u) => {
          setUsuario(u);
          setUsuarioState(u);
        })
        .catch(() => salir());
    }
  }, [auth, usuario, salir]);

  const rol = usuario?.rol || "evaluador";
  const esAdmin = rol === "admin";
  const puedeSubir = rol === "admin" || rol === "investigador";

  const puedeGestionarFotosDeRuta = useCallback(
    (ruta) => {
      if (!ruta) return false;
      if (esAdmin) return true;
      return rol === "investigador" && Boolean(ruta.creado_por) && ruta.creado_por === usuario?.username;
    },
    [esAdmin, rol, usuario?.username]
  );

  const cargarTickets = useCallback(async () => {
    if (!puedeSubir) return;
    try {
      const lista = await get("/api/admin/pruebas/tickets");
      setTickets(lista);
    } catch {
      // Silenciar si aún no hay tickets
    }
  }, [puedeSubir]);

  const cargarFechas = useCallback(
    async (fechaForzada = null) => {
      try {
        const lista = await get("/api/admin/pruebas/fechas");
        setFechas(lista);
        if (fechaForzada) {
          setFechaSeleccionada(fechaForzada);
        } else if (lista.length > 0) {
          setFechaSeleccionada((prev) => (prev && lista.some((f) => f.fecha === prev) ? prev : lista[0].fecha));
        } else {
          setFechaSeleccionada("");
          setDatosDia({ fecha: "", rutas: [], imagenes: [] });
        }
        setError(null);
      } catch (e) {
        if (e.message === "401") salir();
        else setError(`No se pudieron cargar las fechas: ${e.message}`);
      }
    },
    [salir]
  );

  useEffect(() => {
    if (auth) {
      cargarFechas();
      cargarTickets();
    }
  }, [auth, cargarFechas, cargarTickets]);

  const cargarDetalleFecha = useCallback(
    async (f) => {
      if (!f) return;
      setCargando(true);
      try {
        const res = await get(`/api/admin/pruebas/por-fecha?fecha=${f}`);
        setDatosDia(res);
        setError(null);
      } catch (e) {
        if (e.message === "401") salir();
        else setError(`Error cargando datos del ${f}: ${e.message}`);
      } finally {
        setCargando(false);
      }
    },
    [salir]
  );

  useEffect(() => {
    if (auth && fechaSeleccionada) {
      cargarDetalleFecha(fechaSeleccionada);
    }
  }, [auth, fechaSeleccionada, cargarDetalleFecha]);

  const cambiarFecha = (nuevaFecha) => {
    setFechaSeleccionada(nuevaFecha);
    setRutaIdSeleccionada("todas");
    setHoraInicio("");
    setHoraFin("");
  };

  const verTodasLasRutasDelDia = () => {
    setRutaIdSeleccionada("todas");
    setHoraInicio("");
    setHoraFin("");
  };

  const manejarRutaCreada = async (res) => {
    setModalAbierto(false);
    setRutaIdSeleccionada("todas");
    setHoraInicio("");
    setHoraFin("");
    await Promise.all([cargarFechas(res.fecha), cargarTickets()]);
    await cargarDetalleFecha(res.fecha);
  };

  const manejarAprobarTicketAdmin = async (ticketId) => {
    try {
      const res = await postJson(`/api/admin/pruebas/tickets/${ticketId}/aprobar-admin`);
      await Promise.all([cargarFechas(res.fecha), cargarTickets()]);
      await cargarDetalleFecha(res.fecha);
    } catch (e) {
      if (e.message === "401") salir();
      else alert(`No se pudo aprobar el ticket: ${e.message}`);
    }
  };

  const manejarRechazarTicketAdmin = async (ticketId) => {
    if (!window.confirm("¿Rechazar y descartar este ticket pendiente?")) return;
    try {
      await postJson(`/api/admin/pruebas/tickets/${ticketId}/rechazar`);
      await cargarTickets();
    } catch (e) {
      if (e.message === "401") salir();
      else alert(`Error al rechazar ticket: ${e.message}`);
    }
  };

  const manejarDividirGps = async (archivo) => {
    if (!archivo) return;
    setDividiendo(true);
    setMsgDivision(null);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("archivo_gps", archivo);
      const blob = await postFormBlob("/api/admin/pruebas/dividir-gps", fd);

      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const base = archivo.name.replace(/\.[^/.]+$/, "");
      link.href = url;
      link.download = `${base}_por_fecha.zip`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      setMsgDivision(
        `Archivo dividido por fecha local. Se descargó "${base}_por_fecha.zip". Descomprímelo y sube el día que necesites con "+ Agregar ruta".`
      );
    } catch (e) {
      if (e.message === "401") salir();
      else setError(`No se pudo dividir el archivo GPS: ${e.message}`);
    } finally {
      setDividiendo(false);
    }
  };

  const manejarAgregarFotosExtra = async (rutaId, fileList) => {
    const archivos = Array.from(fileList || []);
    if (archivos.length === 0) return;
    setSubiendoFotoId(rutaId);
    try {
      const fd = new FormData();
      archivos.forEach((f) => fd.append("fotos", f));
      await postForm(`/api/admin/pruebas/${rutaId}/imagenes`, fd);
      await cargarDetalleFecha(fechaSeleccionada);
    } catch (e) {
      if (e.message === "401") salir();
      else alert(`No se pudieron subir las fotos: ${e.message}`);
    } finally {
      setSubiendoFotoId(null);
    }
  };

  const manejarEliminarFoto = async (img) => {
    if (!window.confirm(`¿Eliminar la foto "${img.titulo}"?`)) return;
    try {
      await del(`/api/admin/pruebas/imagenes/${img.id}`);
      if (imagenAmpliada?.id === img.id) setImagenAmpliada(null);
      await cargarDetalleFecha(fechaSeleccionada);
    } catch (e) {
      if (e.message === "401") salir();
      else alert(`No se pudo eliminar la foto: ${e.message}`);
    }
  };

  const manejarEliminarRuta = async (ruta) => {
    if (!window.confirm(`¿Eliminar "${ruta.nombre}" y sus gráficos asociados?`)) return;
    try {
      await del(`/api/admin/pruebas/${ruta.id}`);
      if (String(rutaIdSeleccionada) === String(ruta.id)) {
        setRutaIdSeleccionada("todas");
      }
      await cargarFechas();
    } catch (e) {
      if (e.message === "401") salir();
      else alert(`Error al eliminar: ${e.message}`);
    }
  };

  const rutasDelDia = datosDia.rutas || [];
  const imagenesDelDia = datosDia.imagenes || [];

  const hayFiltroHora = Boolean(horaInicio || horaFin);
  const vistaCompletaActiva = rutaIdSeleccionada === "todas" && !hayFiltroHora;

  const rutasFiltradas = useMemo(() => {
    const hIni = horaInicio ? (horaInicio.length === 5 ? `${horaInicio}:00` : horaInicio) : "";
    const hFin = horaFin ? (horaFin.length === 5 ? `${horaFin}:59` : horaFin) : "";

    return rutasDelDia
      .filter((r) => rutaIdSeleccionada === "todas" || String(r.id) === String(rutaIdSeleccionada))
      .map((r) => {
        if (!hIni && !hFin) return r;
        const puntosFiltrados = (r.puntos || []).filter((p) => {
          if (hIni && p.t < hIni) return false;
          if (hFin && p.t > hFin) return false;
          return true;
        });
        return { ...r, puntos: puntosFiltrados };
      })
      .filter((r) => (!hIni && !hFin) || (r.puntos && r.puntos.length > 0));
  }, [rutasDelDia, rutaIdSeleccionada, horaInicio, horaFin]);

  const imagenesFiltradas = useMemo(() => {
    if (rutaIdSeleccionada === "todas") return imagenesDelDia;
    return imagenesDelDia.filter((img) => String(img.ruta_id) === String(rutaIdSeleccionada));
  }, [imagenesDelDia, rutaIdSeleccionada]);

  if (!auth) return <Navigate to="/admin" replace />;

  const todosPuntosVisibles = rutasFiltradas.flatMap((r) => r.puntos || []);
  const totalPuntosGps = todosPuntosVisibles.length;

  const distMaxDia = hayFiltroHora
    ? todosPuntosVisibles.reduce((max, p) => Math.max(max, Number(p.distancia_m || 0)), 0)
    : rutasFiltradas.reduce((max, r) => Math.max(max, Number(r.distancia_max_m || 0)), 0);

  const pdrPromDia = (() => {
    if (rutasFiltradas.length === 0) return "—";
    if (hayFiltroHora) {
      const rec = todosPuntosVisibles.length;
      const lost = todosPuntosVisibles.reduce((acc, p) => acc + Number(p.lost_before || 0), 0);
      const exp = rec + lost;
      return exp > 0 ? ((rec / exp) * 100).toFixed(1) : "—";
    }
    return (
      rutasFiltradas.reduce((acc, r) => acc + Number(r.pdr_pct || 0), 0) / rutasFiltradas.length
    ).toFixed(1);
  })();

  const rssiPromDia = (() => {
    if (rutasFiltradas.length === 0) return "—";
    if (hayFiltroHora) {
      const conRssi = todosPuntosVisibles.filter((p) => p.rssi != null);
      if (conRssi.length === 0) return "—";
      return (conRssi.reduce((acc, p) => acc + Number(p.rssi), 0) / conRssi.length).toFixed(1);
    }
    const rutasConRssi = rutasFiltradas.filter((r) => r.rssi_prom != null);
    if (rutasConRssi.length === 0) return "—";
    return (
      rutasConRssi.reduce((acc, r) => acc + Number(r.rssi_prom), 0) / rutasConRssi.length
    ).toFixed(1);
  })();

  const ticketsPendientes = tickets.filter((t) => t.estado_ticket === "PENDIENTE");

  return (
    <main className={`pagina admin ${darkMode ? "dark" : ""}`}>
      {/* Cabecera principal */}
      <header className="barra header-principal">
        <div className="header-titulo-wrap">
          <div className="header-titulo-fila">
            <h1>Pruebas de Cobertura LoRa</h1>
            <span className="badge-estado vivo">
              <span className="pulso-dot" />
              Telemetría Campo
            </span>
          </div>
          {usuario && (
            <small className="nota">
              Sesión: <strong>{usuario.nombre_completo}</strong> ({usuario.username}) ·{" "}
              <strong>{ETIQUETAS_ROL[rol] || rol}</strong>
            </small>
          )}
        </div>

        <div className="header-acciones">
          <button
            onClick={() => setDarkMode(!darkMode)}
            className="btn-icono"
            title={darkMode ? "Cambiar a modo claro" : "Cambiar a modo oscuro"}
          >
            {darkMode ? (
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="4"></circle>
                <path d="M12 2v2"></path>
                <path d="M12 20v2"></path>
                <path d="m4.93 4.93 1.41 1.41"></path>
                <path d="m17.66 17.66 1.41 1.41"></path>
                <path d="M2 12h2"></path>
                <path d="M20 12h2"></path>
                <path d="m6.34 17.66-1.41 1.41"></path>
                <path d="m19.07 4.93-1.41 1.41"></path>
              </svg>
            ) : (
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>
              </svg>
            )}
          </button>

          <Link to="/admin" className="btn-accion-header">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="19" y1="12" x2="5" y2="12"></line>
              <polyline points="12 19 5 12 12 5"></polyline>
            </svg>
            Panel técnico
          </Link>

          <button onClick={salir} className="btn-accion-header btn-peligro">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path>
              <polyline points="16 17 21 12 16 7"></polyline>
              <line x1="21" y1="12" x2="9" y2="12"></line>
            </svg>
            Salir
          </button>
        </div>
      </header>

      {/* Barra principal de vistas y carga */}
      <div className="barra pc-toolbar">
        <div className="pc-toolbar-izq">
          <button
            type="button"
            onClick={verTodasLasRutasDelDia}
            className={`btn-accion-header ${vistaCompletaActiva ? "activo" : ""}`}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"></polygon>
              <line x1="9" y1="3" x2="9" y2="18"></line>
              <line x1="15" y1="6" x2="15" y2="21"></line>
            </svg>
            Todas las rutas del día
          </button>

          <button
            type="button"
            onClick={() => setMostrarFiltros((prev) => !prev)}
            className={`btn-accion-header ${mostrarFiltros || !vistaCompletaActiva ? "btn-primario" : ""}`}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"></polygon>
            </svg>
            Filtrar fecha / hora {mostrarFiltros ? "▲" : "▼"}
          </button>

          {fechaSeleccionada && (
            <span className="pc-filtro-resumen">
              Fecha: <strong>{fechaSeleccionada}</strong>
              {rutaIdSeleccionada !== "todas" && " · Ruta aislada"}
              {(horaInicio || horaFin) && ` · ${horaInicio || "00:00"}–${horaFin || "23:59"}`}
            </span>
          )}
        </div>

        {puedeSubir && (
          <div className="pc-toolbar-der">
            <label
              className="btn-accion-header"
              style={{ cursor: dividiendo ? "wait" : "pointer", opacity: dividiendo ? 0.7 : 1 }}
              title="Divide un archivo .gpx o .csv con varios días en archivos separados por fecha"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="6" cy="6" r="3"></circle>
                <circle cx="6" cy="18" r="3"></circle>
                <line x1="20" y1="4" x2="8.12" y2="15.88"></line>
                <line x1="14.47" y1="14.48" x2="20" y2="20"></line>
                <line x1="8.12" y1="8.12" x2="12" y2="12"></line>
              </svg>
              {dividiendo ? "Dividiendo..." : "Dividir GPS por fecha"}
              <input
                type="file"
                accept=".gpx,.csv"
                hidden
                disabled={dividiendo}
                onChange={(e) => {
                  manejarDividirGps(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>

            <button
              type="button"
              className="btn-accion-header btn-exito"
              onClick={() => setModalAbierto(true)}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="12" y1="5" x2="12" y2="19"></line>
                <line x1="5" y1="12" x2="19" y2="12"></line>
              </svg>
              Agregar ruta
            </button>
          </div>
        )}
      </div>

      {/* Panel desplegable de selectores */}
      {mostrarFiltros && (
        <section className="tarjeta pc-filtros-panel">
          <div className="pc-campo">
            <label htmlFor="selector-fecha">Fecha de prueba</label>
            <select
              id="selector-fecha"
              className="pc-select"
              value={fechaSeleccionada}
              onChange={(e) => cambiarFecha(e.target.value)}
            >
              {fechas.length === 0 ? (
                <option value="">Sin rutas cargadas aún</option>
              ) : (
                fechas.map((f) => (
                  <option key={f.fecha} value={f.fecha}>
                    {f.fecha} ({f.total_rutas} {f.total_rutas === 1 ? "ruta" : "rutas"} · {f.distancia_max_m ?? 0} m)
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="pc-campo">
            <label htmlFor="selector-ruta">Ruta del día</label>
            <select
              id="selector-ruta"
              className="pc-select"
              value={rutaIdSeleccionada}
              onChange={(e) => setRutaIdSeleccionada(e.target.value)}
            >
              <option value="todas">Todas las rutas del día ({rutasDelDia.length})</option>
              {rutasDelDia.map((r) => (
                <option key={r.id} value={String(r.id)}>
                  [{r.nodo_id || "N01"}] {r.nombre} ({extraerHoraCorta(r.inicio_ts)}–{extraerHoraCorta(r.fin_ts)})
                </option>
              ))}
            </select>
          </div>

          <div className="pc-campo">
            <label htmlFor="filtro-hora-inicio">Hora desde</label>
            <input
              id="filtro-hora-inicio"
              className="pc-input"
              type="time"
              value={horaInicio}
              onChange={(e) => setHoraInicio(e.target.value)}
            />
          </div>

          <div className="pc-campo">
            <label htmlFor="filtro-hora-fin">Hora hasta</label>
            <input
              id="filtro-hora-fin"
              className="pc-input"
              type="time"
              value={horaFin}
              onChange={(e) => setHoraFin(e.target.value)}
            />
          </div>

          {!vistaCompletaActiva && (
            <button type="button" className="btn-accion-header" onClick={verTodasLasRutasDelDia}>
              Limpiar filtros
            </button>
          )}
        </section>
      )}

      {error && <p className="aviso">{error}</p>}
      {msgDivision && <p className="aviso">{msgDivision}</p>}

      {/* Bandeja de Tickets pendientes */}
      {puedeSubir && ticketsPendientes.length > 0 && (
        <section className="tarjeta" style={{ marginBottom: "1rem" }}>
          <div className="tarjeta-cabecera">
            <h3>Tickets de requerimiento pendientes ({ticketsPendientes.length})</h3>
            <span className="nota">Revisión técnica IA</span>
          </div>
          <div className="pc-tickets-lista">
            {ticketsPendientes.map((t) => (
              <div key={t.id} className="pc-ticket-item">
                <div>
                  <div className="pc-ticket-cabecera">
                    <span className="pc-ticket-codigo">{t.codigo_ticket}</span>
                    <span className={`pc-ia-badge ${t.estado_ia}`}>IA: {t.estado_ia}</span>
                    <span>
                      Nodo <strong>{t.nodo_id}</strong> ({t.nodo_nombre}) · Fecha {t.fecha_ruta} · Solicitante:{" "}
                      <strong>{t.username}</strong>
                    </span>
                  </div>
                  <div className="nota" style={{ marginTop: "0.3rem" }}>
                    {t.diagnostico?.resumen}
                  </div>
                </div>

                {esAdmin && (
                  <div className="pc-ticket-acciones">
                    <button
                      type="button"
                      className="btn-accion-header btn-exito"
                      onClick={() => manejarAprobarTicketAdmin(t.id)}
                    >
                      Aprobar e integrar
                    </button>
                    <button
                      type="button"
                      className="btn-accion-header btn-peligro"
                      onClick={() => manejarRechazarTicketAdmin(t.id)}
                    >
                      Rechazar
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Resumen KPI */}
      {rutasFiltradas.length > 0 && (
        <section className="datos">
          <div className="dato">
            <span className="dato-etiqueta">Recorridos visibles</span>
            <span className="dato-valor">{rutasFiltradas.length}</span>
            <span className="dato-etiqueta">
              {rutasFiltradas.length === 1 ? "Ruta activa en mapa" : "Rutas superpuestas"}
            </span>
          </div>
          <div className="dato">
            <span className="dato-etiqueta">Muestras georreferenciadas</span>
            <span className="dato-valor">{totalPuntosGps}</span>
            <span className="dato-etiqueta">Paquetes cruzados con GPS</span>
          </div>
          <div className="dato">
            <span className="dato-etiqueta">Tasa de entrega (PDR)</span>
            <span className="dato-valor">
              {pdrPromDia}
              <small> %</small>
            </span>
            <span className="dato-etiqueta">Efectividad de enlace</span>
          </div>
          <div className="dato">
            <span className="dato-etiqueta">Alcance máximo</span>
            <span className="dato-valor">
              {distMaxDia.toFixed(0)}
              <small> m</small>
            </span>
            <span className="dato-etiqueta">Distancia geodésica al nodo</span>
          </div>
          <div className="dato">
            <span className="dato-etiqueta">Potencia recibida</span>
            <span className="dato-valor">
              {rssiPromDia}
              <small> dBm</small>
            </span>
            <span className="dato-etiqueta">RSSI promedio del tramo</span>
          </div>
        </section>
      )}

      {/* Mapa principal */}
      <section className="tarjeta" style={{ marginBottom: "1.15rem" }}>
        <div className="tarjeta-cabecera">
          <h3>
            Mapa de cobertura y recorrido {fechaSeleccionada ? `· ${fechaSeleccionada}` : ""}
          </h3>
          {cargando && <span className="nota">Sincronizando trazas…</span>}
        </div>

        {rutasDelDia.length === 0 && !cargando ? (
          <div className="pc-mapa-canvas pc-mapa-placeholder">
            <div>
              <p style={{ marginBottom: "0.75rem" }}>No hay rutas guardadas para mostrar todavía.</p>
              {puedeSubir && (
                <button
                  type="button"
                  className="btn-accion-header btn-exito"
                  onClick={() => setModalAbierto(true)}
                >
                  + Subir primera ruta (.gpx / .csv)
                </button>
              )}
            </div>
          </div>
        ) : rutasFiltradas.length === 0 && !cargando ? (
          <div className="pc-mapa-canvas pc-mapa-placeholder">
            <div>
              <p style={{ marginBottom: "0.75rem" }}>
                No hay puntos GPS dentro del rango horario seleccionado ({horaInicio || "00:00"} – {horaFin || "23:59"}).
              </p>
              <button type="button" className="btn-accion-header" onClick={verTodasLasRutasDelDia}>
                Ver todas las rutas del día
              </button>
            </div>
          </div>
        ) : (
          <MapaRutas rutas={rutasFiltradas} />
        )}
      </section>

      {/* Detalle de recorridos del día */}
      {rutasFiltradas.length > 0 && (
        <section className="tarjeta" style={{ marginBottom: "1.15rem" }}>
          <div className="tarjeta-cabecera">
            <h3>Detalle de recorridos · {fechaSeleccionada}</h3>
            <span className="nota">{rutasFiltradas.length} {rutasFiltradas.length === 1 ? "registro" : "registros"}</span>
          </div>

          <div className="pc-rutas-lista">
            {rutasFiltradas.map((r, idx) => {
              const puedeEditarEstaRuta = puedeGestionarFotosDeRuta(r);
              const colorRuta = COLORES_TRAYECTORIA[idx % COLORES_TRAYECTORIA.length];
              return (
                <div
                  key={r.id}
                  className="pc-ruta-item"
                  style={{ borderLeftColor: colorRuta }}
                >
                  <div className="pc-ruta-info">
                    <div className="pc-ruta-titulo-fila">
                      <span className="pc-nodo-tag">{r.nodo_id || "N01"}</span>
                      <strong>{r.nombre}</strong>
                    </div>
                    <div className="pc-ruta-meta">
                      <span>Receptor: {r.nodo_nombre || "Base"}</span>
                      <span>· Autor: <strong>{r.creado_por || "admin"}</strong></span>
                      <span>· {r.inicio_ts} → {r.fin_ts}</span>
                      <span>· {r.puntos.length} pts GPS</span>
                      <span>· PDR <strong>{r.pdr_pct}%</strong></span>
                      <span>· Máx. <strong>{r.distancia_max_m} m</strong></span>
                    </div>
                    {r.notas && <div className="pc-ruta-notas">{r.notas}</div>}
                  </div>

                  <div className="pc-ruta-acciones">
                    {rutasDelDia.length > 1 && String(rutaIdSeleccionada) !== String(r.id) && (
                      <button
                        type="button"
                        className="btn-accion-header"
                        onClick={() => setRutaIdSeleccionada(String(r.id))}
                      >
                        Aislar en mapa
                      </button>
                    )}

                    {puedeEditarEstaRuta && (
                      <label
                        className="btn-accion-header"
                        style={{ cursor: "pointer" }}
                        title="Agregar más fotos de terreno a tu ruta"
                      >
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"></path>
                          <circle cx="12" cy="13" r="4"></circle>
                        </svg>
                        {subiendoFotoId === r.id ? "Subiendo..." : "+ Fotos"}
                        <input
                          type="file"
                          accept="image/png,image/jpeg,image/webp"
                          multiple
                          hidden
                          disabled={subiendoFotoId === r.id}
                          onChange={(e) => {
                            manejarAgregarFotosExtra(r.id, e.target.files);
                            e.target.value = "";
                          }}
                        />
                      </label>
                    )}

                    {esAdmin && (
                      <button
                        type="button"
                        className="btn-accion-header btn-peligro"
                        onClick={() => manejarEliminarRuta(r)}
                      >
                        Eliminar
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Galería inferior protegida */}
      <section className="tarjeta">
        <div className="tarjeta-cabecera">
          <h3>Gráficos e imágenes del día {fechaSeleccionada ? `· ${fechaSeleccionada}` : ""}</h3>
          <span className="nota">Clic para ampliar</span>
        </div>

        {imagenesFiltradas.length === 0 ? (
          <p className="nota" style={{ margin: 0 }}>
            Al seleccionar una fecha con rutas procesadas, aquí aparecerán los gráficos generados y las fotos de terreno.
          </p>
        ) : (
          <div className="pc-galeria-grid">
            {imagenesFiltradas.map((img) => {
              const rutaPadre = rutasDelDia.find((r) => r.id === img.ruta_id);
              const puedeQuitarFoto = img.tipo === "foto" && puedeGestionarFotosDeRuta(rutaPadre);
              return (
                <figure
                  key={img.id}
                  className="pc-galeria-card"
                  onClick={() => setImagenAmpliada(img)}
                >
                  <div className="pc-galeria-img-wrap">
                    <img
                      src={urlArchivoProtegido(img.url)}
                      alt={img.titulo}
                      loading="lazy"
                    />
                  </div>
                  <figcaption className="pc-galeria-pie">
                    <span className="pc-galeria-titulo" title={img.titulo}>
                      {img.titulo}
                    </span>
                    <div className="pc-galeria-acciones">
                      <span className="pc-tipo-pill">
                        {img.tipo === "foto" ? "Foto" : "Gráfico"}
                      </span>
                      {puedeQuitarFoto && (
                        <button
                          type="button"
                          className="pc-btn-quitar-foto"
                          onClick={(e) => {
                            e.stopPropagation();
                            manejarEliminarFoto(img);
                          }}
                          title="Eliminar esta foto de tu ruta"
                        >
                          Quitar
                        </button>
                      )}
                    </div>
                  </figcaption>
                </figure>
              );
            })}
          </div>
        )}
      </section>

      {puedeSubir && (
        <ModalAgregarRuta
          abierto={modalAbierto}
          onCerrar={() => setModalAbierto(false)}
          onCreada={manejarRutaCreada}
          onUnauthorized={salir}
          esAdmin={esAdmin}
        />
      )}

      {imagenAmpliada && (
        <div className="pc-lightbox-overlay" onClick={() => setImagenAmpliada(null)}>
          <div className="pc-lightbox-contenido" onClick={(e) => e.stopPropagation()}>
            <img
              src={urlArchivoProtegido(imagenAmpliada.url)}
              alt={imagenAmpliada.titulo}
            />
            <div className="pc-lightbox-barra">
              <strong>{imagenAmpliada.titulo}</strong>
              {imagenAmpliada.tipo === "foto" &&
                puedeGestionarFotosDeRuta(rutasDelDia.find((r) => r.id === imagenAmpliada.ruta_id)) && (
                  <button
                    type="button"
                    className="btn-accion-header btn-peligro"
                    onClick={() => manejarEliminarFoto(imagenAmpliada)}
                  >
                    Quitar foto
                  </button>
                )}
              <button type="button" className="btn-accion-header" onClick={() => setImagenAmpliada(null)}>
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}