"""Genera predicciones en memoria a 24 h (t+1h ... t+24h) sobre la serie simulada de Nielol.

Prueba directa:
    python tools/Simulador_de_datos/predecir_sim_24h.py
"""
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np

from comun_sim import CSV_DEFECTO, MODELO_PATH, cargar_serie_horaria, construir_sim

TZ_CHILE = ZoneInfo("America/Santiago")
LIM_PM25 = (15.0, 50.0)  # (OMS Bueno, Norma Chile Regular)


def clasificar_y_estufa(promedio_24h: float) -> dict:
    """Clasifica el pronostico diario de PM2.5 y entrega recomendacion de uso de estufa."""
    if promedio_24h <= LIM_PM25[0]:
        return {
            "nombre": "Bueno",
            "color": "green",
            "estufa": "Uso permitido sin restricciones. Prefiere lena seca (<25% humedad) y buena ventilacion.",
            "salud": "Condiciones favorables para actividades al aire libre durante la jornada.",
        }
    if promedio_24h <= LIM_PM25[1]:
        return {
            "nombre": "Regular",
            "color": "yellow",
            "estufa": "Uso moderado recomendado. Evita encender estufa a lena en horario nocturno si cuentas con alternativa electrica o a gas.",
            "salud": "Personas sensibles (ninos, adultos mayores, asmaticos) deben moderar esfuerzos prolongados.",
        }
    return {
        "nombre": "Malo",
        "color": "red",
        "estufa": "Se recomienda NO encender estufas a lena durante las proximas 24 h para evitar episodios criticos.",
        "salud": "Evita actividad fisica intensa al aire libre y manten ventanas cerradas en horas de mayor concentracion.",
    }


def predecir_proximas_24h(
    seed: int = 42,
    modelo_nombre: str | None = None,
    csv_path: Path = CSV_DEFECTO,
    modelo_path: Path = MODELO_PATH,
) -> dict:
    """Ejecuta la prediccion a 24 h en memoria sin escribir en MariaDB."""
    if not modelo_path.exists():
        raise FileNotFoundError(
            f"No existe {modelo_path}. Ejecuta primero: python tools/Simulador_de_datos/entrenar_sim_24h.py"
        )

    paquete = joblib.load(modelo_path)
    modelos = paquete["modelos"]
    nombre = modelo_nombre or paquete["mejor"]
    modelo = modelos[nombre]
    cols = paquete["features"]

    df = cargar_serie_horaria(csv_path, seed=seed, anclar_a_ahora=True)
    X = construir_sim(df, con_objetivo=False)
    ultima_fila = X.iloc[[-1]]
    t_base = ultima_fila.index[0]
    pm25_actual = float(ultima_fila["pm25"].iloc[0])

    deltas = modelo.predict(ultima_fila[cols])[0]
    valores = np.clip(pm25_actual + deltas, 0.0, None)

    predicciones = []
    for h, v in enumerate(valores, start=1):
        t_obj = t_base + timedelta(hours=h)
        predicciones.append({
            "horizonte_h": h,
            "t": t_obj.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "t_local": t_obj.astimezone(TZ_CHILE).strftime("%d/%m %H:%M"),
            "valor": round(float(v), 1),
            "modelo": nombre,
        })

    promedio_24h = round(float(np.mean(valores)), 1)
    idx_max = int(np.argmax(valores))
    pico = predicciones[idx_max]
    cat = clasificar_y_estufa(promedio_24h)

    return {
        "simulado": True,
        "fuente": "Estacion Nielol, Temuco (prediccion 24 h en memoria)",
        "modelo": nombre,
        "seed": seed,
        "t_base": t_base.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "t_base_local": t_base.astimezone(TZ_CHILE).strftime("%d/%m/%Y %H:%M"),
        "pm2_5_actual": round(pm25_actual, 1),
        "promedio_24h_predicho": promedio_24h,
        "maximo_24h_predicho": pico["valor"],
        "hora_pico_local": pico["t_local"],
        "categoria": cat,
        "predicho": predicciones,
    }

def predecir_para_api(
    seed: int = 42,
    horas_real: int = 24,
    todos: bool = True,
    csv_path: Path = CSV_DEFECTO,
    modelo_path: Path = MODELO_PATH,
) -> dict:
    """Devuelve {variable, real, predicho, resumen} listo para React (/admin y /predicciones)."""
    if not modelo_path.exists():
        raise FileNotFoundError(
            f"No existe {modelo_path}. Ejecuta primero: python tools/ml_simulado/entrenar_sim_24h.py"
        )

    paquete = joblib.load(modelo_path)
    modelos = paquete["modelos"]
    mejor_nombre = paquete["mejor"]
    cols = paquete["features"]

    df = cargar_serie_horaria(csv_path, seed=seed, anclar_a_ahora=True)
    X = construir_sim(df, con_objetivo=False)
    ultima_fila = X.iloc[[-1]]
    t_base = ultima_fila.index[0]
    pm25_actual = float(ultima_fila["pm25"].iloc[0])

    # Historial reciente simulado para que el grafico conecte pasado + futuro
    ventana_real = df.iloc[-max(1, min(horas_real, len(df))):]
    real = [
        {"t": idx.strftime("%Y-%m-%dT%H:%M:%SZ"), "valor": round(float(val), 1)}
        for idx, val in ventana_real["pm2_5"].items()
    ]

    seleccion = modelos if todos else {mejor_nombre: modelos[mejor_nombre]}
    predicho = []
    resumen_mejor = None

    for nombre, modelo in seleccion.items():
        deltas = modelo.predict(ultima_fila[cols])[0]
        valores = np.clip(pm25_actual + deltas, 0.0, None)
        puntos_mod = []
        for h, v in enumerate(valores, start=1):
            t_obj = t_base + timedelta(hours=h)
            punto = {
                "t": t_obj.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "valor": round(float(v), 1),
                "modelo": nombre,
            }
            predicho.append(punto)
            puntos_mod.append((t_obj, punto["valor"]))

        if nombre == mejor_nombre:
            prom_24h = round(float(np.mean(valores)), 1)
            t_pico, val_pico = max(puntos_mod, key=lambda x: x[1])
            resumen_mejor = {
                "modelo": nombre,
                "pm2_5_actual": round(pm25_actual, 1),
                "promedio_24h_predicho": prom_24h,
                "maximo_24h_predicho": val_pico,
                "hora_pico_local": t_pico.astimezone(TZ_CHILE).strftime("%d/%m %H:%M"),
                "categoria": clasificar_y_estufa(prom_24h),
            }

    return {
        "simulado": True,
        "variable": "pm2_5",
        "real": real,
        "predicho": predicho,
        "resumen": resumen_mejor,
    }

if __name__ == "__main__":
    res = predecir_proximas_24h(seed=42)
    print(f"Modelo: {res['modelo']} | Base: {res['t_base_local']} | Actual: {res['pm2_5_actual']} ug/m3")
    print(
        f"Pronostico 24 h -> Promedio: {res['promedio_24h_predicho']} ug/m3 | "
        f"Maximo: {res['maximo_24h_predicho']} ug/m3 ({res['hora_pico_local']}) | "
        f"Nivel: {res['categoria']['nombre']}"
    )
    print(f"Estufa: {res['categoria']['estufa']}")