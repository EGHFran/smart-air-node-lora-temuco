import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Line } from "react-chartjs-2";
import {
  Chart as ChartJS,
  LinearScale,
  CategoryScale,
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
import "./Admin.css";

ChartJS.register(LinearScale, CategoryScale, PointElement, LineElement, Tooltip, Legend, Filler, zoomPlugin);

const fecha = (v) =>
  new Date(v).toLocaleString("es-CL", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

const COLOR_NIVEL = {
  green: { borde: "#16a34a", fondo: "rgba(22, 163, 74, 0.14)", texto: "#16a34a" },
  yellow: { borde: "#ca8a04", fondo: "rgba(202, 138, 4, 0.16)", texto: "#ca8a04" },
  red: { borde: "#dc2626", fondo: "rgba(220, 38, 38, 0.14)", texto: "#dc2626" },
};

const opcionesTiempo = (ejes, darkMode) => {
  const colorTexto = darkMode ? "#94a3b8" : "#475569";
  const colorGrilla = darkMode ? "rgba(148, 163, 184, 0.12)" : "rgba(15, 23, 42, 0.06)";

  return {
    responsive: true,
    maintainAspectRatio: false,
    parsing: false,
    animation: false,
    interaction: {
      mode: "index",
      intersect: false,
    },
    scales: {
      x: {
        type: "linear",
        ticks: { callback: fecha, maxTicksLimit: 7, color: colorTexto },
        grid: { display: false },
      },
      ...Object.fromEntries(
        Object.entries(ejes).map(([k, cfg]) => [
          k,
          {
            ...cfg,
            ticks: { ...(cfg.ticks || {}), color: colorTexto },
            title: cfg.title ? { ...cfg.title, color: colorTexto } : undefined,
            grid: { color: colorGrilla, ...(cfg.grid || {}) },
          },
        ])
      ),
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
      tooltip: {
        callbacks: {
          title: (it) => fecha(it[0].parsed.x),
          label: (ctx) => `${ctx.dataset.label}: ${Number(ctx.parsed.y).toFixed(1)} µg/m³`,
        },
      },
      zoom: {
        pan: { enabled: true, mode: "x" },
        zoom: { wheel: { enabled: true }, pinch: { enabled: true }, mode: "x" },
      },
    },
  };
};

const puntos = (arr, k) =>
  (arr || [])
    .filter((p) => p[k] != null && p[k] < 300)
    .map((p) => ({ x: Date.parse(p.t), y: p[k] }));

export default function Predicciones() {
  const [predData, setPredData] = useState(null);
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
          const res = await get(`/api/simulacion/predicciones-24h?horas=24&seed=${seed}&todos=false`);
          setPredData(res);
          setError(null);
        } else {
          const res = await get("/api/publico/predicciones-manana?variable=pm2_5");
          setPredData(res);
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

  if (error && !predData) {
    return (
      <main className={`pagina admin ${darkMode ? "dark" : ""}`}>
        <div className="aviso">No se pudo cargar el pronóstico del aire ({error}).</div>
        <Link to="/" className="btn-accion-header">
          ← Volver al panel principal
        </Link>
      </main>
    );
  }

  if (!predData) {
    return (
      <main className={`pagina admin ${darkMode ? "dark" : ""}`}>
        <div className="estado-carga">
          <p>Cargando pronóstico de calidad del aire…</p>
        </div>
      </main>
    );
  }

  const realPts = puntos(predData.real, "valor");

  // En modo simulado usamos la salida del modelo ganador (ridge_sim24h_v1); en real, rf_v3
  const predichosGanador = simulando
    ? (predData.predicho || [])
    : (predData.predicho || []).filter((p) => p.modelo && p.modelo === "rf_v3");

  const ptsFuturo = predichosGanador
    .filter((p) => p.valor != null && p.valor < 300)
    .map((p) => ({ x: Date.parse(p.t), y: p.valor }));

  // Une el último punto de la serie azul con el inicio de la proyección en modo simulado
  const ptsPronostico =
    simulando && realPts.length > 0 && ptsFuturo.length > 0
      ? [realPts[realPts.length - 1], ...ptsFuturo]
      : ptsFuturo;

  const nombreModelo = simulando
    ? (predData.resumen?.modelo || "ridge_sim24h_v1")
    : "rf_v3";

  const resumen = simulando ? predData.resumen : null;
  const colorClave = resumen?.categoria?.color || "green";
  const estiloNivel = resumen ? (COLOR_NIVEL[colorClave] || COLOR_NIVEL.green) : null;

  const datasetsGrafico = [
    {
      label: simulando ? "PM2.5 simulado (últimas 24 h)" : "PM2.5 real",
      data: realPts,
      borderColor: "#2563eb",
      backgroundColor: "rgba(37, 99, 235, 0.08)",
      fill: true,
      borderWidth: 2.5,
      pointRadius: 0,
      tension: 0.25,
    },
    {
      label: simulando ? `Pronóstico 24 h (${nombreModelo})` : `Predicho (${nombreModelo})`,
      data: ptsPronostico,
      borderColor: "#16a34a",
      backgroundColor: "rgba(22, 163, 74, 0.08)",
      fill: true,
      borderWidth: 3,
      borderDash: [6, 6],
      pointRadius: 0,
      tension: 0.25,
    },
  ];

  return (
    <main className={`pagina admin ${darkMode ? "dark" : ""}`}>
      {/* Cabecera principal */}
      <header className="barra header-principal">
        <div className="header-titulo-wrap">
          <div className="header-titulo-fila">
            <h1>Pronóstico de Calidad del Aire</h1>
            <span className={`badge-estado ${simulando ? "sim" : "vivo"}`}>
              <span className="pulso-dot" />
              {simulando ? "Simulación 24 h" : "En vivo"}
            </span>
          </div>
          <p className="pred-subtitulo">
            {simulando
              ? "Proyección a 24 horas basada en Estación Ñielol · Temuco"
              : "Visualización oficial del modelo predictivo de material particulado fino"}
          </p>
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

          <Link to="/" className="btn-accion-header" title="Volver al panel principal">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>
              <polyline points="9 22 9 12 15 12 15 22"></polyline>
            </svg>
            Panel principal
          </Link>

          <button type="button" onClick={alternarSimulacion} className="btn-accion-header">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="23 4 23 10 17 10"></polyline>
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
            </svg>
            {simulando ? "Volver a datos reales" : "Simulación de datos"}
          </button>
        </div>
      </header>

      {simulando && (
        <p className="aviso">Modo simulación activo: pronóstico a 24 h ejecutado en memoria con Estación Ñielol (sin escribir en BD).</p>
      )}

      {/* Tarjeta de Diagnóstico y Recomendaciones (en modo simulación) */}
      {resumen && estiloNivel && (
        <section className={`pred-hero nivel-${colorClave}`}>
          <div>
            <div className="pred-hero-encabezado">
              <h2>Pronóstico próximas 24 h</h2>
              <span
                className="pred-categoria-pill"
                style={{
                  backgroundColor: estiloNivel.fondo,
                  color: estiloNivel.texto,
                  border: `1px solid ${estiloNivel.borde}55`,
                }}
              >
                {resumen.categoria.nombre}
              </span>
            </div>

            <div className="pred-recomendaciones">
              <div className="pred-rec-item">
                <span className="pred-rec-icono" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"></path>
                  </svg>
                </span>
                <div>
                  <strong>Calefacción y estufa:</strong> {resumen.categoria.estufa}
                </div>
              </div>

              <div className="pred-rec-item">
                <span className="pred-rec-icono" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M22 12h-4l-3 9L9 3l-3 9H2"></path>
                  </svg>
                </span>
                <div>
                  <strong>Salud y actividad física:</strong> {resumen.categoria.salud}
                </div>
              </div>
            </div>
          </div>

          <div className="pred-hero-kpis">
            <div className="pred-kpi-caja destacado">
              <span className="pred-kpi-label">Promedio 24 h predicho</span>
              <span className="pred-kpi-num" style={{ color: estiloNivel.texto }}>
                {resumen.promedio_24h_predicho} <small>µg/m³</small>
              </span>
            </div>

            <div className="pred-kpi-caja">
              <span className="pred-kpi-label">Máximo esperado</span>
              <span className="pred-kpi-num">
                {resumen.maximo_24h_predicho} <small>µg/m³</small>
              </span>
            </div>

            <div className="pred-kpi-caja">
              <span className="pred-kpi-label">Hora pico local</span>
              <span className="pred-kpi-num">{resumen.hora_pico_local}</span>
            </div>
          </div>
        </section>
      )}

      {/* Franja explicativa del modelo */}
      <section className="pred-info-strip">
        <div className="pred-info-contenido">
          <div className="pred-info-icono" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline>
              <polyline points="16 7 22 7 22 13"></polyline>
            </svg>
          </div>
          <div>
            <h3>Metodología de proyección</h3>
            <p>
              {simulando ? (
                <>
                  Curva calculada con el modelo calibrado <strong>{nombreModelo}</strong> sobre series horarias anuales. La línea azul representa las últimas 24 horas y la línea verde discontinua proyecta las próximas 24 horas.
                </>
              ) : (
                <>
                  Estimación generada con el modelo oficial <strong>rf_v3</strong>. La línea azul muestra las mediciones reales del nodo y la línea verde discontinua proyecta la tendencia esperada de PM2.5.
                </>
              )}
            </p>
          </div>
        </div>

        <span className="pred-modelo-tag">Modelo: {nombreModelo}</span>
      </section>

      {/* Gráfico principal */}
      <div className="contenedor-graficos">
        <section className="tarjeta col-12">
          <div className="tarjeta-cabecera">
            <h3>
              {simulando
                ? `PM2.5: últimas 24 h vs. pronóstico 24 h (${nombreModelo})`
                : "PM2.5: real vs. predicho (rf_v3)"}
            </h3>
            <span className="nota">Arrastra para desplazar · Rueda o pellizco para zoom horizontal</span>
          </div>
          <div className="grafico-pred">
            <Line
              data={{ datasets: datasetsGrafico }}
              options={opcionesTiempo(
                {
                  y: { beginAtZero: true, title: { display: true, text: "µg/m³ (PM2.5)" } },
                },
                darkMode
              )}
            />
          </div>
        </section>
      </div>
    </main>
  );
}