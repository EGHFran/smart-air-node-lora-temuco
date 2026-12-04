"""Entrena y evalua modelos multi-salida de PM2.5 a 24 h sobre el CSV anual de Nielol.

Ejecutar una vez:
    python tools/Simulador_de_datos/entrenar_sim_24h.py
"""
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from comun_sim import CSV_DEFECTO, HORIZONTE_HORAS, MODELO_PATH, cargar_serie_horaria, construir_sim
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.multioutput import MultiOutputRegressor

VERSION = "sim24h_v1"
N_FOLDS = 4


def crear_modelos():
    return {
        "ridge": make_pipeline(StandardScaler(), Ridge(alpha=50.0)),
        "rf": RandomForestRegressor(
            n_estimators=120, max_depth=8, min_samples_leaf=10, random_state=0, n_jobs=-1
        ),
        "mlp": make_pipeline(
            StandardScaler(),
            MLPRegressor(
                hidden_layer_sizes=(32, 16), alpha=1.0, max_iter=500, early_stopping=True, random_state=0
            ),
        ),
        "gbr": MultiOutputRegressor(
            GradientBoostingRegressor(
            n_estimators=100, max_depth=2, learning_rate=0.05, subsample=0.8, random_state=0
            ),
    n_jobs=-1,
),
    }


def main():
    df = cargar_serie_horaria(CSV_DEFECTO, seed=42, anclar_a_ahora=False)
    datos, cols, y_cols = construir_sim(df, con_objetivo=True)
    print(f"Filas utiles: {len(datos)} ({datos.index.min()} -> {datos.index.max()})")

    tscv = TimeSeriesSplit(n_splits=N_FOLDS, gap=HORIZONTE_HORAS)
    nombres = ["persistencia", "ridge", "gbr", "rf", "mlp"]
    folds = {k: [] for k in nombres}

    print(f"\nValidacion cruzada temporal ({N_FOLDS} folds, horizonte = {HORIZONTE_HORAS} h)")
    for i, (idx_tr, idx_te) in enumerate(tscv.split(datos), 1):
        train, test = datos.iloc[idx_tr], datos.iloc[idx_te]
        y_tr_delta = train[y_cols].sub(train["pm25"], axis=0)
        y_te_real = test[y_cols].to_numpy()
        pm_now = test["pm25"].to_numpy()[:, None]

        preds = {"persistencia": np.repeat(pm_now, HORIZONTE_HORAS, axis=1)}
        for nombre, m in crear_modelos().items():
            m.fit(train[cols], y_tr_delta)
            preds[nombre] = np.clip(pm_now + m.predict(test[cols]), 0, None)

        for nombre in nombres:
            pr = preds[nombre]
            folds[nombre].append({
                "mae_h": mean_absolute_error(y_te_real, pr),
                "rmse_h": np.sqrt(mean_squared_error(y_te_real, pr)),
                "mae_24": mean_absolute_error(y_te_real.mean(axis=1), pr.mean(axis=1)),
                "rmse_24": np.sqrt(mean_squared_error(y_te_real.mean(axis=1), pr.mean(axis=1))),
                "r2_24": r2_score(y_te_real.mean(axis=1), pr.mean(axis=1)),
            })

    resumen = {k: pd.DataFrame(folds[k]).mean() for k in nombres}
    print("\nPromedio de los 4 folds (ug/m3):")
    print(f"{'modelo':<14}{'MAE(1-24h)':>12}{'RMSE(1-24h)':>13}{'MAE(prom24)':>13}{'RMSE(prom24)':>14}{'R2(prom24)':>12}")
    for nombre in nombres:
        mu = resumen[nombre]
        print(
            f"{nombre:<14}{mu['mae_h']:>12.2f}{mu['rmse_h']:>13.2f}"
            f"{mu['mae_24']:>13.2f}{mu['rmse_24']:>14.2f}{mu['r2_24']:>12.2f}"
        )

    candidatos = [k for k in nombres if k != "persistencia"]
    mejor = min(candidatos, key=lambda k: resumen[k]["rmse_24"])
    print(f"\nMejor modelo (por RMSE promedio 24 h): {mejor}")

    y_full_delta = datos[y_cols].sub(datos["pm25"], axis=0)
    finales = {
        f"{nombre}_{VERSION}": m.fit(datos[cols], y_full_delta)
        for nombre, m in crear_modelos().items()
    }

    joblib.dump(
        {
            "modelos": finales,
            "mejor": f"{mejor}_{VERSION}",
            "features": cols,
            "y_cols": y_cols,
            "horizonte_horas": HORIZONTE_HORAS,
        },
        MODELO_PATH,
    )
    print(f"Modelo guardado en: {MODELO_PATH}")


if __name__ == "__main__":
    main()