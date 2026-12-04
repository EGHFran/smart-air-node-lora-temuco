import numpy as np
import pandas as pd

from tools.alertas_telegram.config import VARIABLES


def resumen(df: pd.DataFrame) -> dict:
    """Promedio, mínimo, pico y % de lecturas sobre la norma por variable."""
    out = {}
    for var, cfg in VARIABLES.items():
        s = df[var].dropna()
        if s.empty:
            out[var] = None
            continue
        pct = (s > cfg["norma"]).mean() * 100 if cfg["norma"] is not None else None
        out[var] = {
            "prom": s.mean(),
            "min": s.min(),
            "max": s.max(),
            "max_fecha": df.loc[s.idxmax(), "fecha"],
            "pct_sobre_norma": pct,
            "n": len(s),
        }
    return out


def nivel(var: str, valor: float) -> str:
    cfg = VARIABLES[var]
    if cfg["critico"] is not None and valor >= cfg["critico"]:
        return "🔴"
    if cfg["norma"] is not None and valor > cfg["norma"]:
        return "🟡"
    return "🟢"


def texto_resumen(titulo: str, res: dict) -> str:
    lineas = [f"📊 <b>{titulo}</b>", ""]
    for var, r in res.items():
        cfg = VARIABLES[var]
        if r is None:
            continue
        u = cfg["unidad"]
        lineas.append(f"<b>{cfg['nombre']}</b>")
        lineas.append(f"  Promedio: {r['prom']:.1f} {u}")
        lineas.append(f"  Pico: {r['max']:.1f} {u} ({r['max_fecha']:%d/%m %H:%M})")
        if r["pct_sobre_norma"] is not None:
            lineas.append(f"  Sobre norma ({cfg['norma']} {u}): {r['pct_sobre_norma']:.1f}% de las lecturas")
        lineas.append("")
    return "\n".join(lineas).strip()


def pronostico(df: pd.DataFrame, var: str, horas: int = 6):
    """
    Pronóstico estadístico simple (NO meteorológico): mezcla la tendencia
    reciente amortiguada con el perfil horario promedio de los últimos días.
    Devuelve una Serie indexada por hora futura, o None si faltan datos.
    """
    s = df.set_index("fecha")[var].dropna().resample("1h").mean().dropna()
    if len(s) < 6:
        return None
    ultimo_t = s.index[-1]
    ahora = pd.Timestamp.now(tz=ultimo_t.tz)
    if ahora - ultimo_t > pd.Timedelta(hours=3):
        return None  # datos demasiado viejos

    reciente = s.iloc[-6:]
    pendiente = np.polyfit(np.arange(len(reciente)), reciente.values, 1)[0]
    ultimo = reciente.iloc[-1]
    perfil = s.groupby(s.index.hour).mean()

    valores, fechas = [], []
    for h in range(1, horas + 1):
        t = ultimo_t + pd.Timedelta(hours=h)
        tendencia = ultimo + pendiente * sum(0.7**k for k in range(1, h + 1))
        peso = 0.7**h
        base = perfil.get(t.hour, ultimo)
        valores.append(max(0.0, peso * tendencia + (1 - peso) * base))
        fechas.append(t)
    return pd.Series(valores, index=fechas)

def _clasificar_ciudadano(pm25: float) -> tuple[str, str, str]:
    if pm25 <= 15:
        return ("🟢", "Bueno", "El aire está limpio. Puedes realizar actividades al aire libre con normalidad.")
    if pm25 <= 50:
        return ("🟡", "Regular", "Calidad aceptable. Niños, adultos mayores y personas con asma deben moderar esfuerzos.")
    if pm25 < 80:
        return ("🟠", "Malo", "Aire contaminado. Evita actividad física intensa al aire libre y ventila por pocos minutos.")
    return ("🔴", "Crítico", "Nivel riesgoso para la salud. Evita exponerte al aire libre y mantén ventanas cerradas.")


def mensaje_alerta_ciudadano(df: pd.DataFrame, pred_1h: dict | None = None, codigo: str = "CIU-REAL") -> str:
    """Mensaje claro y accionable para el ciudadano común."""
    pm25 = df["pm25"].dropna().mean()
    ultima_fecha = df["fecha"].max()
    icono, estado, consejo = _clasificar_ciudadano(pm25)

    lineas = [
        f"{icono} <b>[{codigo}] Aire Temuco — Aviso Ciudadano</b>",
        "",
        f"<b>Estado actual:</b> {estado} (PM2.5: <b>{pm25:.1f} µg/m³</b>)",
    ]
    if pred_1h is not None:
        v_pred = pred_1h["valor"]
        ic_p, est_p, _ = _clasificar_ciudadano(v_pred)
        lineas.append(
            f"<b>Próxima hora ({pred_1h['fecha']:%H:%M}):</b> {ic_p} {est_p} (~{v_pred:.1f} µg/m³)"
        )

    lineas.extend([
        "",
        f"<b>Recomendación:</b> {consejo}",
        f"🕒 {ultima_fecha:%d/%m/%Y %H:%M}",
        "#Ciudadano #DatosReales",
    ])
    return "\n".join(lineas)


def mensaje_alerta_investigador(
    df: pd.DataFrame,
    pred_1h: dict | None = None,
    ventana_min: int = 5,
    codigo: str = "INV-REAL",
) -> str:
    """Mensaje técnico con todas las variables, umbrales y predicción ML (+1 h)."""
    ultima_fecha = df["fecha"].max()
    n_reg = len(df)
    pm25_prom = df["pm25"].dropna().mean() if "pm25" in df and not df["pm25"].dropna().empty else None

    lineas = [
        f"🔬 <b>[{codigo}] Reporte Técnico / Investigador</b>",
        f"Ventana: últimos {ventana_min} min (n={n_reg} lecturas)",
        "",
    ]
    for var, cfg in VARIABLES.items():
        if var not in df:
            continue
        s = df[var].dropna()
        if s.empty:
            continue
        v = s.mean()
        marca = nivel(var, v) if cfg["norma"] is not None or cfg["critico"] is not None else "•"
        lineas.append(f"{marca} <b>{cfg['nombre']}:</b> {v:.1f} {cfg['unidad']} (máx: {s.max():.1f})")

    cfg_pm25 = VARIABLES["pm25"]
    lineas.append("")
    lineas.append(f"<b>Referencia PM2.5:</b> Norma 24h {cfg_pm25['norma']} µg/m³ | Crítico {cfg_pm25['critico']} µg/m³")

    if pred_1h is not None:
        delta_txt = ""
        if pm25_prom is not None:
            delta_txt = f" | Δ {pred_1h['valor'] - pm25_prom:+.1f} µg/m³"
        lineas.append(
            f"<b>ML +1h ({pred_1h['modelo']}):</b> {pred_1h['valor']:.1f} µg/m³ "
            f"para {pred_1h['fecha']:%H:%M}{delta_txt}"
        )
    else:
        lineas.append("<b>ML +1h:</b> Sin predicción reciente en tabla 'predicciones'")

    lineas.extend([
        f"🕒 Último registro (local): {ultima_fecha:%d/%m/%Y %H:%M:%S}",
        "#Investigador #DatosReales",
    ])
    return "\n".join(lineas)