import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Line } from "react-chartjs-2";
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Tooltip,
  Legend,
  Filler,
} from "chart.js";
import zoomPlugin from "chartjs-plugin-zoom";
import { get } from "./api";
import {
  activarSimulacion,
  leerModoSimulacion,
  limpiarSimulacion,
  obtenerSeedSimulacion,
  suscribirSimulacion,
} from "./simSeed";
import "./App.css";

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Legend, Filler, zoomPlugin);

const NIVELES = [
  {
    nombre: "Bueno",
    rango: "≤ 15 µg/m³",
    color: "green",
    texto: "El aire está limpio. Ideal para realizar actividades al aire libre con total tranquilidad.",
  },
  {
    nombre: "Regular",
    rango: "15 – 50 µg/m³",
    color: "yellow",
    texto: "Calidad aceptable. Personas muy sensibles deberían moderar esfuerzos prolongados al aire libre.",
  },
  {
    nombre: "Malo",
    rango: "> 50 µg/m³",
    color: "red",
    texto: "Riesgoso para la salud. Se recomienda evitar actividades físicas intensas al aire libre.",
  },
];

const hora = (t) =>
  new Date(t).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" });

function DatoPrincipal({ etiqueta, valor, unidad, descripcion, tipo, icono }) {
  return (
    <div className="tarjeta-dato-principal">
      <div className="dato-header">
        <span className="etiqueta">{etiqueta}</span>
        <span className={`dato-icono ${tipo}`} aria-hidden="true">
          {icono}
        </span>
      </div>
      <div className="valor-container">
        <span className="valor">{valor ?? "—"}</span>
        <span className="unidad">{valor != null && unidad}</span>
      </div>
      {descripcion && <span className="descripcion">{descripcion}</span>}
    </div>
  );
}

export default function App() {
  const [estado, setEstado] = useState(null);
  const [serie, setSerie] = useState([]);
  const [error, setError] = useState(null);
  const [darkMode, setDarkMode] = useState(() => localStorage.getItem("theme") === "dark");
  const [simulando, setSimulando] = useState(() => leerModoSimulacion());

  useEffect(() => {
    if (darkMode) {
      document.body.classList.add("dark-mode");
      localStorage.setItem("theme", "dark");
    } else {
      document.body.classList.remove("dark-mode");
      localStorage.setItem("theme", "light");
    }
  }, [darkMode]);

  useEffect(() => {
    setSimulando(leerModoSimulacion());
    return suscribirSimulacion((activo) => {
      setSimulando(activo);
    });
  }, []);

  useEffect(() => {
    const cargar = async () => {
      try {
        if (simulando) {
          const seed = obtenerSeedSimulacion();
          const sim = await get(`/api/simulacion/anual-temuco?seed=${seed}`);
          setEstado(sim.estado);
          setSerie(sim.serie_24h);
          setError(null);
        } else {
          const [e, s] = await Promise.all([get("/api/publico/estado"), get("/api/publico/serie24h")]);
          setEstado(e);
          setSerie(s);
          setError(null);
        }
      } catch (e) {
        setError(e.message);
      }
    };
    cargar();
    const id = setInterval(cargar, 60000);
    return () => clearInterval(id);
  }, [simulando]);

  const alternarSimulacion = () => {
    if (simulando) {
      limpiarSimulacion();
      setSimulando(false);
    } else {
      activarSimulacion();
      setSimulando(true);
    }
  };

  if (error && !estado) {
    return (
      <main className="pagina-ciudadana">
        <div className="alerta-error">No se pudo cargar la información climática ({error}).</div>
      </main>
    );
  }
  if (!estado) {
    return (
      <main className="pagina-ciudadana">
        <div className="cargando">Actualizando información del aire en Temuco…</div>
      </main>
    );
  }

  const cat = estado.categoria;
  const prom24 = estado.promedio_24h;

  const grafico = {
    labels: serie.map((p) => hora(p.t)),
    datasets: [
      {
        label: "PM2.5 (µg/m³)",
        data: serie.map((p) => p.pm2_5),
        borderColor: "#2563eb",
        backgroundColor: darkMode ? "rgba(59, 130, 246, 0.14)" : "rgba(37, 99, 235, 0.09)",
        fill: true,
        tension: 0.35,
        pointRadius: 0,
        borderWidth: 2.5,
        yAxisID: "y",
      },
      {
        label: "Temperatura (°C)",
        data: serie.map((p) => p.temperatura),
        borderColor: "#ea580c",
        backgroundColor: "transparent",
        borderWidth: 2,
        pointRadius: 0,
        tension: 0.35,
        yAxisID: "y1",
      },
    ],
  };

  const colorTextoGraf = darkMode ? "#94a3b8" : "#475569";
  const colorGrillaGraf = darkMode ? "rgba(148, 163, 184, 0.12)" : "rgba(15, 23, 42, 0.06)";

  const opciones = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: {
      mode: "index",
      intersect: false,
    },
    plugins: {
      legend: {
        position: "top",
        labels: {
          boxWidth: 14,
          usePointStyle: true,
          color: darkMode ? "#e2e8f0" : "#1e293b",
          font: { family: "Inter, system-ui, sans-serif", size: 12, weight: "600" },
        },
      },
      zoom: {
        pan: { enabled: true, mode: "x" },
        zoom: { wheel: { enabled: true }, pinch: { enabled: true }, mode: "x" },
      },
    },
    scales: {
      x: {
        ticks: { color: colorTextoGraf, maxTicksLimit: 8 },
        grid: { display: false },
      },
      y: {
        position: "left",
        beginAtZero: true,
        ticks: { color: colorTextoGraf },
        title: { display: true, text: "PM2.5 (µg/m³)", color: colorTextoGraf },
        grid: { color: colorGrillaGraf },
      },
      y1: {
        position: "right",
        ticks: { color: colorTextoGraf },
        grid: { drawOnChartArea: false },
        title: { display: true, text: "Temp (°C)", color: colorTextoGraf },
      },
    },
  };

  return (
    <main className="pagina-ciudadana">
      {/* Cabecera */}
      <header className="header-ciudadano">
        <div className="header-marca">
          <div className="marca-isotipo" aria-hidden="true">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2"></path>
              <path d="M9.6 4.6A2 2 0 1 1 11 8H2"></path>
              <path d="M12.6 19.4A2 2 0 1 0 14 16H2"></path>
            </svg>
          </div>
          <div className="header-info">
            <div className="header-titulo-fila">
              <h1>Aire Temuco</h1>
              <span className={`pill-estado-red ${simulando ? "sim" : "vivo"}`}>
                <span className="pulso-dot" />
                {simulando ? "Simulación" : "En vivo"}
              </span>
            </div>
            <p className="subtitulo">Monitoreo ambiental ciudadano en tiempo real</p>
          </div>
        </div>

        <div className="header-acciones">
          <Link
            to="/predicciones"
            className="btn-accion-header primario"
            title="Ver pronóstico de calidad del aire para mañana"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline>
              <polyline points="16 7 22 7 22 13"></polyline>
            </svg>
            Pronóstico
          </Link>

          <a
            href="https://t.me/AireTmco_PC"
            target="_blank"
            rel="noopener noreferrer"
            className="btn-accion-header telegram"
            title="Únete al canal de alertas en Telegram"
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m22 2-7 20-4-9-9-4Z"></path>
              <path d="M22 2 11 13"></path>
            </svg>
            Telegram
          </a>

          <button
            type="button"
            onClick={alternarSimulacion}
            className={`btn-accion-header ${simulando ? "sim-activa" : ""}`}
          >
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="23 4 23 10 17 10"></polyline>
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
            </svg>
            {simulando ? "Datos reales" : "Simulación"}
          </button>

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

          <Link to="/admin" className="btn-accion-header" title="Panel técnico y administración">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="3"></circle>
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
            </svg>
            Admin
          </Link>
        </div>
      </header>

      {simulando && (
        <div className="aviso-banner">
          Modo simulación activo: serie anual basada en Estación Ñielol, Temuco (sin guardar en BD).
        </div>
      )}

      {!simulando && !estado.datos_vigentes && (
        <div className="aviso-banner">
          El nodo ambiental no ha reportado en los últimos 30 minutos. Los valores corresponden a la última lectura registrada.
        </div>
      )}

      {/* Tarjeta Hero de Estado del Aire */}
      {cat && (
        <section className={`banner-estado ${cat.color}`}>
          <div>
            <div className="estado-badge">Calidad del aire · Promedio móvil 24 h</div>
            <div className="estado-fila-titulo">
              <h2>{cat.nombre}</h2>
            </div>
            <p>{cat.recomendacion}</p>
          </div>

          {prom24 && (
            <div className="banner-promedios">
              <div className="prom-caja">
                <span className="prom-caja-label">Prom. PM2.5</span>
                <span className="prom-caja-valor">
                  {prom24.pm2_5 != null ? Number(prom24.pm2_5).toFixed(1) : "—"} <small>µg/m³</small>
                </span>
              </div>
              <div className="prom-caja">
                <span className="prom-caja-label">Prom. PM10</span>
                <span className="prom-caja-valor">
                  {prom24.pm10 != null ? Number(prom24.pm10).toFixed(1) : "—"} <small>µg/m³</small>
                </span>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Métricas instantáneas */}
      <section className="grilla-datos">
        <DatoPrincipal
          tipo="pm25"
          etiqueta="PM2.5 actual"
          valor={estado.actual.pm2_5 != null ? Number(estado.actual.pm2_5).toFixed(1) : null}
          unidad="µg/m³"
          descripcion="Material particulado fino"
          icono={
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="3"></circle>
              <circle cx="19" cy="5" r="2"></circle>
              <circle cx="5" cy="19" r="2"></circle>
              <circle cx="5" cy="6" r="1.5"></circle>
              <circle cx="18" cy="18" r="1.5"></circle>
            </svg>
          }
        />

        <DatoPrincipal
          tipo="pm10"
          etiqueta="PM10 actual"
          valor={estado.actual.pm10 != null ? Number(estado.actual.pm10).toFixed(1) : null}
          unidad="µg/m³"
          descripcion="Partículas en suspensión"
          icono={
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"></path>
            </svg>
          }
        />

        <DatoPrincipal
          tipo="temp"
          etiqueta="Temperatura"
          valor={estado.actual.temperatura?.toFixed(1)}
          unidad="°C"
          descripcion="Condición térmica exterior"
          icono={
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"></path>
            </svg>
          }
        />

        <DatoPrincipal
          tipo="hum"
          etiqueta="Humedad relativa"
          valor={estado.actual.humedad?.toFixed(0)}
          unidad="%"
          descripcion="Saturación ambiental"
          icono={
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"></path>
            </svg>
          }
        />
      </section>

      {/* Gráfico de últimas 24 horas */}
      <section className="tarjeta-seccion">
        <div className="tarjeta-header">
          <h3>Evolución de las últimas 24 horas</h3>
          <span className="actualizacion-txt">
            Actualizado:{" "}
            {estado.ultima_lectura
              ? new Date(estado.ultima_lectura).toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit" })
              : "—"}
          </span>
        </div>
        <div className="contenedor-grafico-grande">
          <Line data={grafico} options={opciones} />
        </div>
      </section>

      {/* Guía educativa de salud */}
      <section className="tarjeta-seccion educativa">
        <h3>¿Qué significan estos niveles para tu salud?</h3>
        <div className="lista-niveles">
          {NIVELES.map((n) => (
            <div key={n.nombre} className={`nivel-item ${n.color}`}>
              <div className="nivel-top">
                <div className="nivel-titulo-wrap">
                  <span className={`nivel-dot ${n.color}`} />
                  <b>{n.nombre}</b>
                </div>
                <span className="nivel-rango">{n.rango}</span>
              </div>
              <p>{n.texto}</p>
            </div>
          ))}
        </div>
        <div className="fuente-info">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="10"></circle>
            <line x1="12" y1="16" x2="12" y2="12"></line>
            <line x1="12" y1="8" x2="12.01" y2="8"></line>
          </svg>
          <span>Referencias basadas en guías de la OMS y la Norma Primaria de Calidad del Aire en Chile (PM2.5 24 h).</span>
        </div>
      </section>
    </main>
  );
}