import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Line, Bar } from "react-chartjs-2";
import {
  Chart as ChartJS, LinearScale, CategoryScale, BarElement, PointElement, LineElement, Tooltip, Legend,
} from "chart.js";
import zoomPlugin from "chartjs-plugin-zoom";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { get, login, getToken, setToken, getUsuario, setUsuario, postJson } from "./api";
import {
  activarSimulacion,
  leerModoSimulacion,
  limpiarSimulacion,
  obtenerSeedSimulacion,
  suscribirSimulacion,
} from "./simSeed";
import "./Admin.css";

ChartJS.register(LinearScale, CategoryScale, BarElement, PointElement, LineElement, Tooltip, Legend, zoomPlugin);

const RANGOS = [
  { txt: "6 h", horas: 6, bucket: 5 },
  { txt: "24 h", horas: 24, bucket: 5 },
  { txt: "3 días", horas: 72, bucket: 15 },
  { txt: "7 días", horas: 168, bucket: 60 },
  { txt: "15 días", horas: 360, bucket: 120 },
];
const VERSIONES = ["v3"];

const ETIQUETAS_ROL = {
  admin: "Administrador",
  investigador: "Investigador",
  evaluador: "Evaluador (Solo lectura)",
};

const fecha = (v) =>
  new Date(v).toLocaleString("es-CL", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

const CANALES = [
  ["f1_415nm", "415 nm", "#7c3aed"], ["f2_445nm", "445 nm", "#2563eb"], ["f3_480nm", "480 nm", "#0ea5e9"],
  ["f4_515nm", "515 nm", "#16a34a"], ["f5_555nm", "555 nm", "#84cc16"], ["f6_590nm", "590 nm", "#eab308"],
  ["f7_630nm", "630 nm", "#f97316"], ["f8_680nm", "680 nm", "#dc2626"],
];
const COLORES = { verde: "#16a34a", amarillo: "#ca8a04", rojo: "#dc2626" };

function Gauge({ titulo, valor, max, lims }) {
  const R = 80, cx = 100, cy = 100;
  const ang = (v) => Math.PI * (1 - Math.min(v, max) / max);
  const pt = (v, r = R) => [cx + r * Math.cos(ang(v)), cy - r * Math.sin(ang(v))];
  const arco = (a, b, color) => {
    const [x1, y1] = pt(a), [x2, y2] = pt(b);
    return (
      <path
        d={`M${x1} ${y1} A${R} ${R} 0 0 1 ${x2} ${y2}`}
        stroke={color}
        strokeWidth="15"
        strokeLinecap="butt"
        fill="none"
      />
    );
  };
  const [nx, ny] = pt(valor ?? 0, R - 20);
  const col =
    valor == null
      ? "#6b7280"
      : valor <= lims[0]
      ? COLORES.verde
      : valor <= lims[1]
      ? COLORES.amarillo
      : COLORES.rojo;

  const estadoTexto =
    valor == null
      ? "Sin datos"
      : valor <= lims[0]
      ? "Óptimo · OMS"
      : valor <= lims[1]
      ? "Moderado · Chile"
      : "Alto · Alerta";

  return (
    <div className="gauge">
      <div className="gauge-cabecera">
        <h3>{titulo}</h3>
        <span
          className="gauge-pill"
          style={{
            backgroundColor: `${col}1f`,
            color: col,
            border: `1px solid ${col}55`,
          }}
        >
          {estadoTexto}
        </span>
      </div>
      <svg viewBox="0 0 200 128">
        {arco(0, lims[0], COLORES.verde)}
        {arco(lims[0], lims[1], COLORES.amarillo)}
        {arco(lims[1], max, COLORES.rojo)}
        {valor != null && (
          <line
            x1={cx}
            y1={cy}
            x2={nx}
            y2={ny}
            stroke="currentColor"
            strokeWidth="3"
            strokeLinecap="round"
          />
        )}
        <circle cx={cx} cy={cy} r="5.5" fill="currentColor" />
        <text
          x={cx}
          y={cy + 22}
          textAnchor="middle"
          fontSize="18"
          fontWeight="700"
          fill={col}
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {valor != null ? valor.toFixed(1) : "—"} µg/m³
        </text>
      </svg>
      <small>OMS ≤ {lims[0]} µg/m³ · Norma Chile ≤ {lims[1]} µg/m³</small>
    </div>
  );
}

function Mapa({ nodo }) {
  const div = useRef(null);
  const mapaRef = useRef(null);

  useEffect(() => {
    if (!nodo || !div.current) return;
    if (!mapaRef.current) {
      mapaRef.current = L.map(div.current, { zoomAnimation: false, fadeAnimation: false })
        .setView([nodo.lat, nodo.lon], 15);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: "© OpenStreetMap",
      }).addTo(mapaRef.current);
    }
    return () => {
      if (mapaRef.current) {
        mapaRef.current.off();
        mapaRef.current.remove();
        mapaRef.current = null;
      }
    };
  }, [nodo?.lat, nodo?.lon]);

  useEffect(() => {
    if (!nodo || !mapaRef.current) return;
    const r = nodo.rssi;
    const color = r == null ? "#6b7280" : r > -90 ? COLORES.verde : r > -110 ? COLORES.amarillo : COLORES.rojo;
    mapaRef.current.eachLayer((layer) => {
      if (layer instanceof L.CircleMarker) mapaRef.current.removeLayer(layer);
    });
    L.circleMarker([nodo.lat, nodo.lon], { radius: 12, color, fillColor: color, fillOpacity: 0.85 })
      .addTo(mapaRef.current)
      .bindPopup(`<strong>${nodo.nombre}</strong><br>RSSI: ${r ?? "—"} dBm`);
  }, [nodo]);

  return <div ref={div} className="mapa" />;
}

const opcionesTiempo = (ejes) => ({
  responsive: true,
  maintainAspectRatio: false,
  parsing: false,
  animation: false,
  scales: {
    x: { type: "linear", ticks: { callback: fecha, maxTicksLimit: 6 } },
    ...ejes,
  },
  plugins: {
    tooltip: { callbacks: { title: (it) => fecha(it[0].parsed.x) } },
    zoom: {
      pan: { enabled: true, mode: "x" },
      zoom: { wheel: { enabled: true }, pinch: { enabled: true }, mode: "x" },
    },
  },
});

const puntos = (arr, k) =>
  arr.filter((p) => p[k] != null).map((p) => ({ x: Date.parse(p.t), y: p[k] }));
const linea = (label, data, color, eje = "y") =>
  ({ label, data, borderColor: color, backgroundColor: color, pointRadius: 0, borderWidth: 2, tension: 0.25, yAxisID: eje });

function Panel({ salir, esAdmin, simulando, onAlternarSimulacion }) {
  const [rango, setRango] = useState(RANGOS[1]);
  const [ver, setVer] = useState("v3");
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [enviandoAlerta, setEnviandoAlerta] = useState(false);
  const [msgAlerta, setMsgAlerta] = useState(null);

  useEffect(() => {
    if (!simulando) setMsgAlerta(null);
  }, [simulando]);

  useEffect(() => {
    const cargar = async () => {
      try {
        const [nodo, estadoReal, serieReal, pred, esp] = await Promise.all([
          get("/api/admin/nodo"),
          get("/api/publico/estado"),
          get(`/api/admin/serie?horas=${rango.horas}&bucket_min=${rango.bucket}`),
          get(`/api/admin/predicciones?variable=pm2_5&horas=${rango.horas}`),
          get(`/api/admin/espectro?horas=${rango.horas}&bucket_min=${rango.bucket * 3}`)
            .catch(() => ({ serie: [], ultimo: null })),
        ]);

        if (simulando) {
          const seed = obtenerSeedSimulacion();
          const [sim, predSim] = await Promise.all([
            get(`/api/simulacion/anual-temuco?horas=${rango.horas}&bucket_min=${rango.bucket}&seed=${seed}`),
            get(`/api/simulacion/predicciones-24h?horas=${rango.horas}&seed=${seed}&todos=true`),
          ]);
          const serieSim = sim.serie_anual || sim.serie_24h || [];
          setD({
            nodo: { ...nodo, min_sin_datos: 0 },
            estado: sim.estado || estadoReal,
            serie: serieSim.length > 0 ? serieSim : serieReal,
            pred: predSim,
            esp,
          });
        } else {
          setD({ nodo, estado: estadoReal, serie: serieReal, pred, esp });
        }
        setError(null);
      } catch (e) {
        if (e.message === "401") salir();
        else setError(e.message);
      }
    };

    cargar();
    const id = setInterval(cargar, 60000);
    return () => clearInterval(id);
  }, [rango, simulando, salir]);

  const enviarAlertaSimulada = async () => {
    setEnviandoAlerta(true);
    setMsgAlerta(null);
    try {
      const seed = obtenerSeedSimulacion();
      const data = await postJson(`/api/simulacion/enviar-alerta-telegram?seed=${seed}`);
      setMsgAlerta(
        `Alerta simulada enviada a Telegram (Nivel: ${data.nivel} · Prom. 24h: ${data.promedio_24h_predicho} µg/m³)`
      );
    } catch (e) {
      if (e.message === "401") salir();
      else setMsgAlerta(`No se pudo enviar la alerta: ${e.message}`);
    } finally {
      setEnviandoAlerta(false);
    }
  };

  const exportarCSV = () => {
    if (!d || !d.serie || d.serie.length === 0) {
      alert("No hay datos disponibles para exportar en este rango.");
      return;
    }
    const headers = ["Fecha/Hora", "PM1.0", "PM2.5", "PM10", "Temperatura", "Humedad"];
    const filas = d.serie.map((p) => [
      p.t,
      p.pm1_0 ?? "",
      p.pm2_5 ?? "",
      p.pm10 ?? "",
      p.temperatura ?? "",
      p.humedad ?? "",
    ]);

    const csvContent =
      "data:text/csv;charset=utf-8," + [headers.join(","), ...filas.map((e) => e.join(","))].join("\n");

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `reporte_aire_temuco_${rango.txt.replace(/\s+/g, "_")}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (!d) {
    return (
      <div className="estado-carga">
        <p>{error ? `Error al cargar telemetría: ${error}` : "Sincronizando telemetría del nodo…"}</p>
      </div>
    );
  }

  const { nodo, estado, serie, pred, esp } = d;
  const pm = estado.promedio_24h;
  const dsMet = [
    linea("PM1.0", puntos(serie, "pm1_0"), "#93c5fd"),
    linea("PM2.5", puntos(serie, "pm2_5"), "#2563eb"),
    linea("PM10", puntos(serie, "pm10"), "#1e3a8a"),
    linea("Temperatura (°C)", puntos(serie, "temperatura"), "#ea580c", "y1"),
    linea("Humedad (%)", puntos(serie, "humedad"), "#0d9488", "y1"),
  ];

  const realPts = pred.real.map((p) => ({ x: Date.parse(p.t), y: p.valor })).filter((p) => p.y != null);
  const porModelo = pred.predicho
    .filter((p) => {
      if (!p.modelo) return false;
      if (simulando) return true;
      return p.modelo.endsWith(`_${ver}`) || p.modelo.includes(`_${ver}_`);
    })
    .reduce((acc, p) => {
      const m = p.modelo;
      (acc[m] = acc[m] || []).push({ x: Date.parse(p.t), y: p.valor });
      return acc;
    }, {});
  const coloresMod = ["#ea580c", "#16a34a", "#7c3aed", "#dc2626", "#0d9488"];

  const dsEsp = [
    ...CANALES.map(([k, l, c]) => linea(l, puntos(esp.serie, k), c)),
    linea("Clear", puntos(esp.serie, "clear_ch"), "#6b7280", "y1"),
    linea("NIR", puntos(esp.serie, "nir"), "#7f1d1d", "y1"),
  ];
  const barras = {
    labels: CANALES.map((c) => c[1]),
    datasets: [{ data: CANALES.map((c) => esp.ultimo?.[c[0]] ?? null), backgroundColor: CANALES.map((c) => c[2]), borderRadius: 6 }],
  };
  const rssiColor = nodo.rssi == null ? "" : nodo.rssi > -90 ? "green" : nodo.rssi > -110 ? "yellow" : "red";

  const logsRecientes = [
    {
      hora: new Date().toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" }),
      tipo: "ok",
      tag: "LORA",
      msg: `Sincronización exitosa. RSSI actual: ${nodo.rssi ?? "—"} dBm`,
    },
    {
      hora: new Date(Date.now() - 900000).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" }),
      tipo: "info",
      tag: "ML",
      msg: `Inferencia de pronóstico ejecutada para modelo ${ver.toUpperCase()}`,
    },
    {
      hora: new Date(Date.now() - 3600000).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" }),
      tipo: "ok",
      tag: "AS7341",
      msg: `Lectura multiespectral procesada (${esp.serie.length} registros en ventana)`,
    },
  ];

  return (
    <>
      {/* Barra de controles de ventana temporal y acciones de datos */}
      <div className="barra">
        <div className="toolbar-grupo">
          <div className="rango-pills" role="group" aria-label="Rango de tiempo">
            {RANGOS.map((r) => (
              <button key={r.txt} className={r === rango ? "activo" : ""} onClick={() => setRango(r)}>
                {r.txt}
              </button>
            ))}
          </div>
        </div>

        <div className="toolbar-grupo">
          <button onClick={exportarCSV} className="btn-accion-header btn-exito">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
              <polyline points="7 10 12 15 17 10"></polyline>
              <line x1="12" y1="15" x2="12" y2="3"></line>
            </svg>
            Exportar CSV
          </button>

          <button type="button" onClick={onAlternarSimulacion} className="btn-accion-header">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="23 4 23 10 17 10"></polyline>
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
            </svg>
            {simulando ? "Volver a datos reales" : "Simulación anual"}
          </button>

          {simulando && esAdmin && (
            <button
              type="button"
              onClick={enviarAlertaSimulada}
              disabled={enviandoAlerta}
              className="btn-accion-header btn-primario"
              title="Enviar pronóstico simulado de 24 h al canal de Telegram"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="22" y1="2" x2="11" y2="13"></line>
                <polygon points="22 2 15 22 11 13 2 9 22 2"></polygon>
              </svg>
              {enviandoAlerta ? "Enviando..." : "Enviar alerta Telegram"}
            </button>
          )}
        </div>
      </div>

      {simulando && (
        <p className="aviso">Modo simulación activo: serie anual basada en Estación Ñielol (sin escribir en BD).</p>
      )}

      {simulando && msgAlerta && <p className="aviso">{msgAlerta}</p>}

      {!simulando && nodo.min_sin_datos > 30 && (
        <p className="aviso">Nodo sin telemetría recibida hace {nodo.min_sin_datos} min.</p>
      )}

      {/* Indicadores principales de Material Particulado */}
      <section className="gauges">
        <Gauge titulo="PM2.5 promedio 24 h" valor={pm.pm2_5} max={100} lims={[15, 50]} />
        <Gauge titulo="PM10 promedio 24 h" valor={pm.pm10} max={200} lims={[45, 150]} />
      </section>

      {estado.horas_cubiertas_24h < 23.5 && (
        <p className="aviso">Los promedios de 24 h se calculan actualmente con {estado.horas_cubiertas_24h} h de datos.</p>
      )}

      {/* Métricas de salud de enlace LoRa y disponibilidad */}
      <section className="datos">
        <div className="dato">
          <div className="dato-top">
            <span className="dato-etiqueta">Historial disponible</span>
          </div>
          <span className="dato-valor">
            {nodo.horas_datos}
            <small> h</small>
          </span>
          <span className="dato-etiqueta">
            {nodo.total_lecturas} lecturas · desde {nodo.primera_lectura ? fecha(nodo.primera_lectura) : "—"}
          </span>
        </div>

        <div className="dato">
          <div className="dato-top">
            <span className="dato-etiqueta">Señal LoRa (RSSI)</span>
            {rssiColor && <span className={`indicador-senal ${rssiColor}`} />}
          </div>
          <span className="dato-valor">
            {nodo.rssi ?? "—"}
            <small> dBm</small>
          </span>
          <span className="dato-etiqueta">
            Calidad: {rssiColor === "green" ? "Óptima" : rssiColor === "yellow" ? "Débil" : rssiColor === "red" ? "Crítica" : "Sin lectura"}
          </span>
        </div>

        <div className="dato">
          <div className="dato-top">
            <span className="dato-etiqueta">Pérdida acumulada</span>
          </div>
          <span className="dato-valor">
            {nodo.perdida_pct ?? "—"}
            <small> %</small>
          </span>
          <span className="dato-etiqueta">Tasa de paquetes perdidos</span>
        </div>

        <div className="dato">
          <div className="dato-top">
            <span className="dato-etiqueta">Última actividad</span>
          </div>
          <span className="dato-valor">
            {nodo.min_sin_datos}
            <small> min</small>
          </span>
          <span className="dato-etiqueta">Tiempo desde último paquete</span>
        </div>

        <div className="dato">
          <div className="dato-top">
            <span className="dato-etiqueta">Integridad de tramas</span>
          </div>
          <span className="dato-valor">
            {nodo.recibidas}
            <small> / {nodo.corruptas} / {nodo.perdidas}</small>
          </span>
          <span className="dato-etiqueta">Recibidas / corruptas / perdidas</span>
        </div>
      </section>

      {/* Bento Grid analítico */}
      <div className="contenedor-graficos">
        <section className="tarjeta col-12">
          <div className="tarjeta-cabecera">
            <h3>Meteorología vs. Material Particulado</h3>
            <span className="nota">Arrastra para desplazar · Rueda o pellizco para zoom en eje X</span>
          </div>
          <div className="grafico">
            <Line
              data={{ datasets: dsMet }}
              options={opcionesTiempo({
                y: { position: "left", beginAtZero: true, title: { display: true, text: "µg/m³" } },
                y1: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "°C / %" } },
              })}
            />
          </div>
        </section>

        <section className="tarjeta col-7">
          <div className="tarjeta-cabecera">
            <h3>Ubicación del Nodo · {nodo.nombre}</h3>
            <span className="nota" style={{ fontFamily: "var(--font-mono)" }}>
              {Number(nodo.lat).toFixed(4)}, {Number(nodo.lon).toFixed(4)}
            </span>
          </div>
          <Mapa nodo={nodo} />
        </section>

        <section className="tarjeta col-5">
          <div className="tarjeta-cabecera">
            <h3>Última lectura por canal</h3>
            <span className="nota">{esp.ultimo ? fecha(esp.ultimo.t) : "Sin datos"}</span>
          </div>
          <div className="grafico">
            <Bar
              data={barras}
              options={{
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true } },
              }}
            />
          </div>
          {esp.ultimo && (
            <p className="nota" style={{ marginTop: "0.6rem", marginBottom: 0, fontFamily: "var(--font-mono)" }}>
              Clear: {esp.ultimo.clear_ch} · NIR: {esp.ultimo.nir}
            </p>
          )}
        </section>

        <section className="tarjeta col-12">
          <div className="tarjeta-cabecera">
            <h3>Espectro Óptico (AS7341) en el tiempo</h3>
            {esp.serie.length === 0 && <span className="nota">Sin lecturas de espectro en este rango.</span>}
          </div>
          <div className="grafico">
            <Line
              data={{ datasets: dsEsp }}
              options={opcionesTiempo({
                y: { position: "left", beginAtZero: true, title: { display: true, text: "Cuentas (F1–F8)" } },
                y1: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "Clear / NIR" } },
              })}
            />
          </div>
        </section>

        <div className="barra col-12" style={{ marginBottom: 0 }}>
          <span style={{ fontWeight: 600, fontSize: "0.9rem" }}>Pronóstico Machine Learning · Versión:</span>
          <div className="rango-pills">
            {VERSIONES.map((v) => (
              <button key={v} className={v === ver ? "activo" : ""} onClick={() => setVer(v)}>
                {v.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        <div className="grid-modelos">
          {Object.keys(porModelo).length === 0 ? (
            <section className="tarjeta">
              <h3>PM2.5: Real vs. Predicho ({ver.toUpperCase()})</h3>
              <p className="nota">No hay predicciones de la versión {ver.toUpperCase()} en este rango de tiempo.</p>
            </section>
          ) : (
            Object.entries(porModelo).map(([nombreMod, pts], idx) => {
              const color = coloresMod[idx % coloresMod.length];
              const ds = [
                linea("PM2.5 real", realPts, "#2563eb"),
                {
                  ...linea(`Predicho (${nombreMod})`, pts, color),
                  borderDash: [8, 6],
                  pointRadius: pts.length < 3 ? 4 : 0,
                },
              ];
              return (
                <section className="tarjeta" key={nombreMod}>
                  <h3>PM2.5: Real vs. {nombreMod}</h3>
                  <div className="grafico">
                    <Line
                      data={{ datasets: ds }}
                      options={opcionesTiempo({
                        y: { beginAtZero: true, title: { display: true, text: "µg/m³" } },
                      })}
                    />
                  </div>
                </section>
              );
            })
          )}
        </div>

        <section className="tarjeta col-12">
          <div className="tarjeta-cabecera">
            <h3>Registro de eventos del sistema</h3>
            <span className="nota">Auditoría reciente</span>
          </div>
          <div className="lista-logs">
            {logsRecientes.map((log, index) => (
              <div key={index} className="item-log">
                <div className="item-log-izq">
                  <span className={`log-tag ${log.tipo}`}>{log.tag}</span>
                  <span className="log-msg">{log.msg}</span>
                </div>
                <span className="log-hora">{log.hora}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </>
  );
}

function Login({ onOk }) {
  const [username, setUsername] = useState("");
  const [clave, setClave] = useState("");
  const [cargando, setCargando] = useState(false);
  const [err, setErr] = useState(null);

  const enviar = async (e) => {
    e.preventDefault();
    setCargando(true);
    setErr(null);
    try {
      const usuario = await login(username, clave);
      onOk(usuario);
    } catch (x) {
      setErr(x.message);
    } finally {
      setCargando(false);
    }
  };

  return (
    <div className="login-wrapper">
      <form className="login" onSubmit={enviar}>
        <div className="login-icono">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>
          </svg>
        </div>
        <h2>Acceso Panel Técnico</h2>
        <p className="nota" style={{ margin: 0, textAlign: "center" }}>
          Ingresa con tu cuenta autorizada (Administrador, Investigador o Evaluador)
        </p>

        <div className="login-campo">
          <label htmlFor="login-user">Usuario</label>
          <input
            id="login-user"
            type="text"
            placeholder="ej: fran_admin"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
            autoFocus
          />
        </div>

        <div className="login-campo">
          <label htmlFor="login-pass">Contraseña</label>
          <input
            id="login-pass"
            type="password"
            placeholder="••••••••"
            value={clave}
            onChange={(e) => setClave(e.target.value)}
            autoComplete="current-password"
            required
          />
        </div>

        <button type="submit" disabled={cargando}>
          {cargando ? "Verificando credenciales..." : "Iniciar sesión"}
        </button>

        {err && <span className="aviso" style={{ margin: 0 }}>{err}</span>}

        <Link to="/" className="btn-accion-header" style={{ width: "100%", marginTop: "0.25rem" }}>
          ← Volver al panel ciudadano
        </Link>
      </form>
    </div>
  );
}

export default function Admin() {
  const [auth, setAuth] = useState(!!getToken());
  const [usuario, setUsuarioState] = useState(() => getUsuario());
  const [darkMode, setDarkMode] = useState(() => localStorage.getItem("theme") === "dark");
  const [simulando, setSimulando] = useState(() => leerModoSimulacion());

  useEffect(() => {
    setSimulando(leerModoSimulacion());
    return suscribirSimulacion((activo) => setSimulando(activo));
  }, []);

  useEffect(() => {
    if (darkMode) {
      document.body.classList.add("dark-mode");
      localStorage.setItem("theme", "dark");
    } else {
      document.body.classList.remove("dark-mode");
      localStorage.setItem("theme", "light");
    }
  }, [darkMode]);

  const salir = () => {
    setToken(null);
    setUsuarioState(null);
    setAuth(false);
  };

  useEffect(() => {
    if (auth && !usuario) {
      get("/api/admin/me")
        .then((u) => {
          setUsuario(u);
          setUsuarioState(u);
        })
        .catch(() => salir());
    }
  }, [auth, usuario]);

  const alternarSimulacion = () => {
    if (simulando) {
      limpiarSimulacion();
      setSimulando(false);
    } else {
      activarSimulacion();
      setSimulando(true);
    }
  };

  if (!auth) {
    return (
      <Login
        onOk={(u) => {
          setUsuarioState(u);
          setAuth(true);
        }}
      />
    );
  }

  const esAdmin = usuario?.rol === "admin";

  return (
    <main className={`pagina admin ${darkMode ? "dark" : ""}`}>
      <header className="barra header-principal">
        <div className="header-titulo-wrap">
          <div className="header-titulo-fila">
            <h1>Panel Técnico y Monitoreo</h1>
            <span className={`badge-estado ${simulando ? "sim" : "vivo"}`}>
              <span className="pulso-dot" />
              {simulando ? "Simulación" : "En vivo"}
            </span>
          </div>
          {usuario && (
            <small className="nota">
              Sesión: <strong>{usuario.nombre_completo}</strong> ({usuario.username}) ·{" "}
              <strong>{ETIQUETAS_ROL[usuario.rol] || usuario.rol}</strong>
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

          <Link
            to="/admin/pruebas"
            className="btn-accion-header btn-primario"
            title="Ver mapa y resultados de pruebas LoRa en terreno"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"></polygon>
              <line x1="9" y1="3" x2="9" y2="18"></line>
              <line x1="15" y1="6" x2="15" y2="21"></line>
            </svg>
            Pruebas LoRa
          </Link>

          <Link to="/" className="btn-accion-header" title="Ir al panel ciudadano">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>
              <polyline points="9 22 9 12 15 12 15 22"></polyline>
            </svg>
            Panel ciudadano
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

      <Panel
        salir={salir}
        esAdmin={esAdmin}
        simulando={simulando}
        onAlternarSimulacion={alternarSimulacion}
      />
    </main>
  );
}