"""Utilidades compartidas para el entrenamiento y prediccion a 24 h sobre datos simulados."""
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
BASE_DIR = Path(__file__).resolve().parent
CSV_DEFECTO = BASE_DIR.parent / "Simulador_de_datos" / "datos_251125_261125.csv"
MODELO_PATH = BASE_DIR / "modelo_sim_24h.joblib"
HORIZONTE_HORAS = 24  # Prediccion multi-salida: t+1h ... t+24h


def cargar_serie_horaria(
    csv_path: Path = CSV_DEFECTO,
    seed: int = 42,
    anclar_a_ahora: bool = False,
) -> pd.DataFrame:
    """Lee el CSV de Nielol, completa huecos en memoria y agrega temperatura/humedad simuladas."""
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
    s = s[~s.index.duplicated(keep="last")].resample("1h").mean().interpolate(method="time", limit_direction="both")

    if anclar_a_ahora:
        s.index = s.index.tz_localize(timezone.utc)
        ahora_utc = pd.Timestamp(datetime.now(timezone.utc)).floor("h")
        s.index = s.index + (ahora_utc - s.index[-1])
        ruido_pm = rng.normal(0.0, 0.8, size=len(s))
        pm25 = np.clip(s.to_numpy() + ruido_pm, 0.0, None)
    else:
        pm25 = s.to_numpy()

    n = len(s)
    meses = s.index.month.to_numpy()
    horas = s.index.hour.to_numpy()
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

    return pd.DataFrame(
        {"pm2_5": pm25, "temperatura": temp, "humedad": hum},
        index=s.index,
    )


def construir_sim(df: pd.DataFrame, con_objetivo: bool = True):
    """Construye variables de entrada y, opcionalmente, las 24 salidas futuras (t+1h ... t+24h)."""
    p = df["pm2_5"]
    X = pd.DataFrame(index=df.index)
    X["pm25"] = p
    for k in (1, 3, 6, 12, 24):
        X[f"pm25_lag{k}"] = p.shift(k)
    X["pm25_media24h"] = p.rolling(24).mean()
    X["pm25_std24h"] = p.rolling(24).std()
    X["pm25_max24h"] = p.rolling(24).max()
    X["temp"] = df["temperatura"]
    X["hum"] = df["humedad"]

    h = df.index.hour
    doy = df.index.dayofyear
    X["hora_sin"], X["hora_cos"] = np.sin(2 * np.pi * h / 24), np.cos(2 * np.pi * h / 24)
    X["dia_sin"], X["dia_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)

    if not con_objetivo:
        return X.dropna()

    Y = pd.DataFrame({f"futuro_{k}h": p.shift(-k) for k in range(1, HORIZONTE_HORAS + 1)}, index=df.index)
    datos = pd.concat([X, Y], axis=1).dropna()
    return datos, list(X.columns), list(Y.columns)