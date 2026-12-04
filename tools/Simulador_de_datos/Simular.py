from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
CSV_DEFECTO = BASE_DIR / "datos_251125_261125.csv"


def construir_payload_simulacion(
    csv_path: Path = CSV_DEFECTO,
    horas_ventana: int = 24,
    bucket_min: int = 5,
    seed: int = 42,
) -> dict:
    rng = np.random.default_rng(seed)
    df = pd.read_csv(csv_path, sep=";", dtype=str)
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
    df.columns = [c.strip() for c in df.columns]

    for c in ["Registros validados", "Registros preliminares", "Registros no validados"]:
        df[c + "_num"] = pd.to_numeric(
            df[c].str.replace(",", ".", regex=False).str.strip(),
            errors="coerce",
        )

    pm25_raw = (
        df["Registros validados_num"]
        .combine_first(df["Registros preliminares_num"])
        .combine_first(df["Registros no validados_num"])
    )

    fecha_str = df["FECHA (YYMMDD)"].str.strip()
    hora_str = df["HORA (HHMM)"].str.strip().str.zfill(4)
    es_2400 = hora_str == "2400"
    hora_norm = np.where(es_2400, "0000", hora_str)
    ts = pd.to_datetime("20" + fecha_str + " " + hora_norm, format="%Y%m%d %H%M", errors="coerce")
    ts = ts + pd.to_timedelta(np.where(es_2400, 1, 0), unit="D")

    s = pd.Series(pm25_raw.to_numpy(dtype=float), index=ts).dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")].interpolate(method="time", limit_direction="both")

    # Localizar en UTC y anclar al múltiplo de 5 minutos actual
    s.index = s.index.tz_localize(timezone.utc)
    ahora_utc = pd.Timestamp(datetime.now(timezone.utc)).floor("5min")
    s.index = s.index + (ahora_utc - s.index[-1])

    # Remuestrear la ventana reciente cada 5 minutos (o bucket_min)
    paso = f"{bucket_min}min"
    inicio_ventana = ahora_utc - pd.Timedelta(hours=horas_ventana)
    s_ventana = s[s.index >= inicio_ventana - pd.Timedelta(hours=1)]
    s_5min = s_ventana.resample(paso).interpolate(method="time")
    s_5min = s_5min[(s_5min.index >= inicio_ventana) & (s_5min.index <= ahora_utc)]

    n = len(s_5min)
    ruido = rng.normal(0.0, 0.8, size=n)
    pm25 = np.clip(s_5min.to_numpy() + ruido, 0.0, None)
    pm10 = np.clip(pm25 * 1.22 + rng.normal(0.0, 0.7, size=n), 0.0, None)
    pm1_0 = np.clip(pm25 * 0.78 + rng.normal(0.0, 0.4, size=n), 0.0, None)

    meses = s_5min.index.month.to_numpy()
    horas = s_5min.index.hour.to_numpy() + s_5min.index.minute.to_numpy() / 60.0
    # Ciclo estacional + variación diaria de temperatura en Temuco
    temp = (
        12.5
        - 5.5 * np.cos(2 * np.pi * (meses - 1) / 12)
        - 3.2 * np.cos(2 * np.pi * (horas - 3) / 24)
        + rng.normal(0.0, 0.3, size=n)
    )
    hum = np.clip(
        72.0
        + 10.0 * np.cos(2 * np.pi * (meses - 1) / 12)
        + 8.0 * np.cos(2 * np.pi * (horas - 3) / 24)
        + rng.normal(0.0, 1.2, size=n),
        25.0,
        98.0,
    )

    serie_5min = [
        {
            "t": t.isoformat(),
            "pm1_0": round(float(a), 1),
            "pm2_5": round(float(b), 1),
            "pm10": round(float(c), 1),
            "temperatura": round(float(d), 1),
            "humedad": round(float(e), 0),
        }
        for t, a, b, c, d, e in zip(s_5min.index, pm1_0, pm25, pm10, temp, hum)
    ]

    # Últimas 24 h (288 puntos de 5 min) para estado y vista ciudadana
    puntos_24h = int(24 * 60 / bucket_min)
    ultimos_24h = serie_5min[-puntos_24h:] if len(serie_5min) >= puntos_24h else serie_5min
    prom_24h = float(np.mean([x["pm2_5"] for x in ultimos_24h])) if ultimos_24h else 0.0
    prom10_24h = float(np.mean([x["pm10"] for x in ultimos_24h])) if ultimos_24h else 0.0
    actual = ultimos_24h[-1]

    return {
        "simulado": True,
        "fuente": f"Estación Ñielol, Temuco (simulación cada {bucket_min} min en memoria)",
        "estado": {
            "datos_vigentes": True,
            "ultima_lectura": actual["t"],
            "horas_cubiertas_24h": 24.0,
            "promedio_24h": {"pm2_5": round(prom_24h, 1), "pm10": round(prom10_24h, 1)},
            "actual": actual,
        },
        "serie_24h": ultimos_24h,
        "serie_anual": serie_5min,
    }