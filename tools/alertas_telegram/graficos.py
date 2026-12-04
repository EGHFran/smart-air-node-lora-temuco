import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

from tools.alertas_telegram.config import TZ, VARIABLES


def grafico_reporte(df, titulo: str, pred_pm25: pd.Series | None = None) -> io.BytesIO:
    """PNG de alta resolución: material particulado (con normas) + temp/humedad.
    Si se entrega pred_pm25 (Serie indexada por fecha), dibuja la proyección a +24 h.
    """
    sns.set_theme(style="whitegrid", context="talk")

    span = df["fecha"].max() - df["fecha"].min()
    # Si son datos horarios (ej. simulación de 24 h), no resamplear a 10 min para evitar huecos NaN
    regla = "10min" if (span.days < 2 and len(df) > 72) else "1h"
    cols_disp = [c for c in VARIABLES if c in df.columns]
    d = df.set_index("fecha")[cols_disp].resample(regla).mean()

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(14, 9), sharex=True, gridspec_kw={"height_ratios": [2, 1]}
    )

    colores = {"pm1": "#4c9be8", "pm25": "#e8744c", "pm10": "#7a5195"}
    for var, c in colores.items():
        if var not in d or d[var].dropna().empty:
            continue
        s = d[var].dropna()
        ax1.plot(s.index, s.values, label=VARIABLES[var]["nombre"], color=c, linewidth=2)
        norma = VARIABLES[var]["norma"]
        if norma is not None:
            ax1.axhline(
                norma,
                color=c,
                linestyle="--",
                alpha=0.6,
                linewidth=1.2,
                label=f"Norma {VARIABLES[var]['nombre']} ({norma})",
            )

    ultimo_t = None
    if pred_pm25 is not None and not pred_pm25.empty:
        serie_pred = pred_pm25.dropna()
        if "pm25" in d and not d["pm25"].dropna().empty:
            ultimo_t = d["pm25"].dropna().index[-1]
            ultimo_v = d["pm25"].dropna().iloc[-1]
            serie_pred = pd.concat([pd.Series([ultimo_v], index=[ultimo_t]), serie_pred])
            ax1.axvline(ultimo_t, color="#6b7280", linestyle="-.", alpha=0.7, linewidth=1.3)
        ax1.plot(
            serie_pred.index,
            serie_pred.values,
            color="#e8744c",
            linestyle=":",
            linewidth=2.6,
            marker="o",
            markersize=4,
            label="PM2.5 predicho (+24 h)",
        )

    ymax = max(55, ax1.get_ylim()[1] * 1.18)
    ax1.set_ylim(bottom=0, top=ymax)
    ax1.set_ylabel("µg/m³")
    ax1.set_title(titulo, fontweight="bold")
    ax1.legend(ncol=3, fontsize=11, loc="upper left")

    if "temp" in d and not d["temp"].dropna().empty:
        s_t = d["temp"].dropna()
        ax2.plot(s_t.index, s_t.values, color="#d9534f", linewidth=2, label="Temperatura (°C)")
    ax2.set_ylabel("°C", color="#d9534f")

    ax3 = ax2.twinx()
    if "hum" in d and not d["hum"].dropna().empty:
        s_h = d["hum"].dropna()
        ax3.plot(s_h.index, s_h.values, color="#337ab7", linewidth=2, label="Humedad (%)")
    ax3.set_ylabel("%", color="#337ab7")
    ax3.grid(False)

    if ultimo_t is not None:
        ax2.axvline(ultimo_t, color="#6b7280", linestyle="-.", alpha=0.7, linewidth=1.3)

    h2, l2 = ax2.get_legend_handles_labels()
    h3, l3 = ax3.get_legend_handles_labels()
    if h2 or h3:
        ax2.legend(
            h2 + h3,
            l2 + l3,
            loc="upper right" if ultimo_t is not None else "upper left",
            ncol=2,
            fontsize=11,
        )

    fmt = "%d/%m %H:%M" if pred_pm25 is not None else ("%H:%M" if span.days < 2 else "%d/%m")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter(fmt, tz=d.index.tz))
    fig.autofmt_xdate()
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200)
    plt.close(fig)
    buf.seek(0)
    return buf