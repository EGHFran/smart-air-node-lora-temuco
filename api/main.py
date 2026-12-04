"""
API de telemetria de calidad del aire (FastAPI) -> lee MariaDB (solo lectura).

Publico : /api/publico/estado, /api/publico/serie24h, /api/publico/predicciones-manana
Auth    : /api/admin/login, /api/admin/me
Admin   : /api/admin/serie, /api/admin/nodo, /api/admin/predicciones, /api/admin/espectro, /api/admin/pruebas/*
"""
import base64
import hashlib
import hmac
import importlib.util
import json
import os
import random
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import bcrypt
import pymysql
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from pruebas_campo import crear_router_pruebas, db_campo

load_dotenv()

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": int(os.getenv("DB_PORT")),
    "user": os.getenv("DB_USER"),      # usuario de SOLO LECTURA en telemetria_iot6
    "password": os.getenv("DB_PASS", ""),
    "database": os.getenv("DB_NAME", "telemetria_iot6"),
    "charset": "utf8mb4",
    "cursorclass": pymysql.cursors.DictCursor,
    "autocommit": True,
}
NODO_DEFECTO = os.getenv("NODO_DEFECTO", "N01")
TOKEN_SECRET = os.getenv("TOKEN_SECRET", "").encode()
TOKEN_HORAS = 8
MINUTOS_VIGENTE = 30

# Umbrales (ug/m3, promedio 24 h): (limite_bueno OMS, limite_regular norma Chile)
LIM_PM25 = (15, 50)
LIM_PM10 = (45, 150)

# Hash dummy para evitar enumeracion de usuarios por tiempo de respuesta
_DUMMY_HASH = bcrypt.hashpw(b"clave_falsa_de_respaldo", bcrypt.gensalt(rounds=12))
_INTENTOS_FALLIDOS: dict[str, list[float]] = defaultdict(list)
MAX_INTENTOS_LOGIN = 5
VENTANA_BLOQUEO_SEG = 300

app = FastAPI(title="API Calidad del Aire - Temuco")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


# ---------- Utilidades ----------
@contextmanager
def db():
    conn = pymysql.connect(**DB_CONFIG)
    try:
        yield conn.cursor()
    finally:
        conn.close()


def consultar(sql, params=()):
    with db() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def iso(dt):
    if not dt:
        return None
    if isinstance(dt, str):
        dt = datetime.strptime(dt[:19], "%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def a_float(v):
    return None if v is None else float(v)


def nivel(valor, limites):
    """0 = Bueno, 1 = Regular, 2 = Malo."""
    if valor is None:
        return None
    if valor <= limites[0]:
        return 0
    return 1 if valor <= limites[1] else 2


CATEGORIAS = [
    ("Bueno", "green", "El aire está limpio. Puedes realizar actividades al aire libre con normalidad."),
    ("Regular", "yellow", "Calidad aceptable. Personas sensibles (niños, adultos mayores, asmáticos) deberían reducir el esfuerzo intenso al aire libre."),
    ("Malo", "red", "Aire contaminado. Evita el ejercicio al aire libre y mantén ventanas cerradas si es posible."),
]


# ---------- Autenticacion multiusuario firmada con roles ----------
def crear_token(username: str, nombre_completo: str, rol: str) -> str:
    payload = {
        "u": username,
        "n": nombre_completo,
        "r": rol,
        "exp": int(time.time()) + TOKEN_HORAS * 3600,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    firma = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{firma}"


def decodificar_token(token: str) -> dict | None:
    if not TOKEN_SECRET or not token:
        return None
    try:
        b64, firma = token.split(".", 1)
        esperado = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(firma, esperado):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) <= time.time():
            return None
        if payload.get("r") not in {"admin", "investigador", "evaluador"}:
            return None
        return payload
    except Exception:
        return None


bearer = HTTPBearer(auto_error=False)


def requiere_autenticado(cred: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    payload = decodificar_token(cred.credentials) if cred else None
    if payload is None:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    return payload


def requiere_subida(usuario: dict = Depends(requiere_autenticado)) -> dict:
    if usuario.get("r") not in {"admin", "investigador"}:
        raise HTTPException(status_code=403, detail="Tu rol es de solo lectura")
    return usuario


def requiere_admin(usuario: dict = Depends(requiere_autenticado)) -> dict:
    if usuario.get("r") != "admin":
        raise HTTPException(status_code=403, detail="Se requieren permisos de administrador")
    return usuario


app.include_router(
    crear_router_pruebas(
        requiere_autenticado=requiere_autenticado,
        requiere_subida=requiere_subida,
        requiere_admin=requiere_admin,
        verificar_token_fn=decodificar_token,
    )
)


class Login(BaseModel):
    username: str
    password: str


def _verificar_rate_limit(clave_cliente: str):
    ahora = time.time()
    recientes = [t for t in _INTENTOS_FALLIDOS[clave_cliente] if ahora - t < VENTANA_BLOQUEO_SEG]
    _INTENTOS_FALLIDOS[clave_cliente] = recientes
    if len(recientes) >= MAX_INTENTOS_LOGIN:
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos fallidos. Espera 5 minutos antes de volver a intentar.",
        )


@app.post("/api/admin/login")
def login(datos: Login, request: Request):
    if not TOKEN_SECRET:
        raise HTTPException(status_code=500, detail="Servidor sin TOKEN_SECRET configurado")

    ip = request.client.host if request.client else "desconocida"
    username_clean = datos.username.strip().lower()
    clave_rl = f"{ip}:{username_clean}"
    _verificar_rate_limit(clave_rl)

    with db_campo() as cur:
        cur.execute(
            """
            SELECT id, username, nombre_completo, password_hash, rol, activo
            FROM usuarios
            WHERE username = %s
            LIMIT 1
            """,
            (username_clean,),
        )
        usuario = cur.fetchone()

    hash_objetivo = usuario["password_hash"].encode("utf-8") if usuario else _DUMMY_HASH
    clave_ok = bcrypt.checkpw(datos.password.encode("utf-8"), hash_objetivo)

    if not usuario or not usuario.get("activo") or not clave_ok:
        _INTENTOS_FALLIDOS[clave_rl].append(time.time())
        time.sleep(0.8)
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")

    _INTENTOS_FALLIDOS.pop(clave_rl, None)
    with db_campo() as cur:
        cur.execute("UPDATE usuarios SET ultimo_login = NOW() WHERE id = %s", (usuario["id"],))

    token = crear_token(usuario["username"], usuario["nombre_completo"], usuario["rol"])
    return {
        "token": token,
        "expira_horas": TOKEN_HORAS,
        "usuario": {
            "username": usuario["username"],
            "nombre_completo": usuario["nombre_completo"],
            "rol": usuario["rol"],
        },
    }


@app.get("/api/admin/me")
def perfil_actual(usuario: dict = Depends(requiere_autenticado)):
    return {
        "username": usuario["u"],
        "nombre_completo": usuario["n"],
        "rol": usuario["r"],
    }


# ---------- Consultas compartidas ----------
def serie_bucket(columnas, nodo, horas, bucket_min, tabla="lecturas_raw"):
    """Promedios por intervalo. 'columnas' y 'tabla' son constantes del codigo, no del usuario."""
    seg = bucket_min * 60
    selects = ", ".join(f"AVG({c}) AS {c}" for c in columnas)
    sql = f"""
        SELECT DATE_ADD(CAST('1970-01-01' AS DATETIME),
                   INTERVAL (TIMESTAMPDIFF(SECOND,'1970-01-01',timestamp) DIV %s * %s) SECOND) AS t,
               {selects}
        FROM {tabla}
        WHERE nodo_id = %s AND timestamp >= UTC_TIMESTAMP() - INTERVAL %s HOUR
        GROUP BY t ORDER BY t"""
    filas = consultar(sql, (seg, seg, nodo, horas))
    return [{"t": iso(f["t"]), **{c: a_float(f[c]) for c in columnas}} for f in filas]


# ---------- Publico (sin autenticacion, solo datos ambientales agregados) ----------
@app.get("/api/publico/estado")
def estado(nodo_id: str = NODO_DEFECTO):
    ult = consultar(
        """SELECT timestamp, pm2_5, pm10, temperatura, humedad,
                  TIMESTAMPDIFF(MINUTE, timestamp, UTC_TIMESTAMP()) AS min_sin_datos
           FROM lecturas_raw WHERE nodo_id = %s ORDER BY id DESC LIMIT 1""",
        (nodo_id,),
    )
    if not ult:
        raise HTTPException(status_code=404, detail="Sin datos para este nodo")
    ult = ult[0]
    prom = consultar(
        """SELECT AVG(pm2_5) AS pm2_5, AVG(pm10) AS pm10, MIN(timestamp) AS p, MAX(timestamp) AS u FROM lecturas_raw
           WHERE nodo_id = %s AND timestamp >= UTC_TIMESTAMP() - INTERVAL 24 HOUR""",
        (nodo_id,),
    )[0]
    p25, p10 = a_float(prom["pm2_5"]), a_float(prom["pm10"])
    horas_cub = round((prom["u"] - prom["p"]).total_seconds() / 3600, 1) if prom["p"] else 0
    niveles = [n for n in (nivel(p25, LIM_PM25), nivel(p10, LIM_PM10)) if n is not None]
    cat = CATEGORIAS[max(niveles)] if niveles else None
    return {
        "nodo_id": nodo_id,
        "ultima_lectura": iso(ult["timestamp"]),
        "datos_vigentes": ult["min_sin_datos"] <= MINUTOS_VIGENTE,
        "actual": {
            "pm2_5": ult["pm2_5"],
            "pm10": ult["pm10"],
            "temperatura": a_float(ult["temperatura"]),
            "humedad": a_float(ult["humedad"]),
        },
        "promedio_24h": {"pm2_5": p25, "pm10": p10},
        "horas_cubiertas_24h": horas_cub,
        "categoria": None
        if cat is None
        else {"nombre": cat[0], "color": cat[1], "recomendacion": cat[2]},
    }


@app.get("/api/publico/serie24h")
def serie24h(nodo_id: str = NODO_DEFECTO):
    return serie_bucket(["pm2_5", "temperatura", "humedad"], nodo_id, 24, 60)


@app.get("/api/publico/predicciones-manana")
def predicciones_manana(
    nodo_id: str = NODO_DEFECTO,
    variable: str = Query("pm2_5", pattern="^(pm2_5|pm10|temperatura)$"),
):
    pred = consultar(
        """SELECT timestamp, valor_predicho, modelo FROM predicciones
           WHERE nodo_id = %s AND variable = %s
             AND timestamp >= UTC_TIMESTAMP() - INTERVAL 6 HOUR ORDER BY timestamp""",
        (nodo_id, variable),
    )
    real = serie_bucket([variable], nodo_id, 6, 5)
    return {
        "variable": variable,
        "real": [{"t": r["t"], "valor": r[variable]} for r in real],
        "predicho": [
            {"t": iso(p["timestamp"]), "valor": p["valor_predicho"], "modelo": p["modelo"]}
            for p in pred
        ],
    }


# ---------- Panel privado (cualquier rol autenticado: admin, investigador, evaluador) ----------
@app.get("/api/admin/serie", dependencies=[Depends(requiere_autenticado)])
def admin_serie(
    nodo_id: str = NODO_DEFECTO,
    horas: int = Query(24, ge=1, le=720),
    bucket_min: int = Query(5, ge=1, le=1440),
):
    cols = ["pm1_0", "pm2_5", "pm10", "temperatura", "humedad", "presion"]
    return serie_bucket(cols, nodo_id, horas, bucket_min)


@app.get("/api/admin/nodo", dependencies=[Depends(requiere_autenticado)])
def admin_nodo(nodo_id: str = NODO_DEFECTO):
    filas = consultar(
        """SELECT n.nombre, n.lat, n.lon, m.rssi, m.recibidas, m.corruptas, m.perdidas,
                  ROUND(100 * m.perdidas / NULLIF(m.recibidas + m.perdidas, 0), 2) AS perdida_pct,
                  TIMESTAMPDIFF(MINUTE, m.timestamp, UTC_TIMESTAMP()) AS min_sin_datos,
                  m.timestamp
           FROM nodos n JOIN lecturas_raw m ON m.nodo_id = n.nodo_id
           WHERE n.nodo_id = %s
             AND m.id = (SELECT MAX(id) FROM lecturas_raw WHERE nodo_id = n.nodo_id)""",
        (nodo_id,),
    )
    if not filas:
        raise HTTPException(status_code=404, detail="Nodo sin datos o no registrado en 'nodos'")
    f = filas[0]
    r = consultar(
        "SELECT MIN(timestamp) AS p, MAX(timestamp) AS u, COUNT(*) AS n "
        "FROM lecturas_raw WHERE nodo_id = %s",
        (nodo_id,),
    )[0]
    horas_datos = round((r["u"] - r["p"]).total_seconds() / 3600, 1) if r["p"] else 0
    return {
        "horas_datos": horas_datos,
        "primera_lectura": iso(r["p"]),
        "total_lecturas": r["n"],
        "nodo_id": nodo_id,
        "nombre": f["nombre"],
        "lat": float(f["lat"]),
        "lon": float(f["lon"]),
        "rssi": f["rssi"],
        "recibidas": f["recibidas"],
        "corruptas": f["corruptas"],
        "perdidas": f["perdidas"],
        "perdida_pct": a_float(f["perdida_pct"]),
        "min_sin_datos": f["min_sin_datos"],
        "ultima_lectura": iso(f["timestamp"]),
    }


@app.get("/api/admin/predicciones", dependencies=[Depends(requiere_autenticado)])
def admin_predicciones(
    nodo_id: str = NODO_DEFECTO,
    variable: str = Query("pm2_5", pattern="^(pm2_5|pm10|temperatura)$"),
    horas: int = Query(24, ge=1, le=720),
):
    real = serie_bucket([variable], nodo_id, horas, 5)
    pred = consultar(
        """SELECT timestamp, valor_predicho, modelo FROM predicciones
           WHERE nodo_id = %s AND variable = %s
             AND timestamp >= UTC_TIMESTAMP() - INTERVAL %s HOUR ORDER BY timestamp""",
        (nodo_id, variable, horas),
    )
    return {
        "variable": variable,
        "real": [{"t": r["t"], "valor": r[variable]} for r in real],
        "predicho": [
            {"t": iso(p["timestamp"]), "valor": p["valor_predicho"], "modelo": p["modelo"]}
            for p in pred
        ],
    }


ESP_COLS = [
    "f1_415nm",
    "f2_445nm",
    "f3_480nm",
    "f4_515nm",
    "f5_555nm",
    "f6_590nm",
    "f7_630nm",
    "f8_680nm",
    "clear_ch",
    "nir",
]


@app.get("/api/admin/espectro", dependencies=[Depends(requiere_autenticado)])
def admin_espectro(
    nodo_id: str = NODO_DEFECTO,
    horas: int = Query(24, ge=1, le=720),
    bucket_min: int = Query(15, ge=1, le=1440),
):
    serie = serie_bucket(ESP_COLS, nodo_id, horas, bucket_min, "lecturas_espectro")
    ult = consultar(
        f"SELECT timestamp, {', '.join(ESP_COLS)} FROM lecturas_espectro "
        "WHERE nodo_id = %s ORDER BY id DESC LIMIT 1",
        (nodo_id,),
    )
    ultimo = None if not ult else {"t": iso(ult[0]["timestamp"]), **{c: ult[0][c] for c in ESP_COLS}}
    return {"serie": serie, "ultimo": ultimo}


@app.get("/api/salud")
def salud():
    consultar("SELECT 1")
    return {"ok": True}


# ---------- Simulador de datos ----------
BASE_PROYECTO = Path(__file__).resolve().parent.parent
SIMULADOR_PATH = BASE_PROYECTO / "tools" / "Simulador_de_datos" / "Simular.py"
CSV_NIELOL_PATH = BASE_PROYECTO / "tools" / "Simulador_de_datos" / "datos_251125_261125.csv"
ML_SIM_DIR = BASE_PROYECTO / "tools" / "ml_simulado"
PREDECIR_SIM_PATH = ML_SIM_DIR / "predecir_sim_24h.py"
ALERTAS_SIM_PATH = BASE_PROYECTO / "tools" / "alertas_telegram" / "alertas_sim_24h.py"


@app.post("/api/simulacion/enviar-alerta-telegram", dependencies=[Depends(requiere_admin)])
def simulacion_enviar_alerta_telegram(seed: int | None = Query(None)):
    if not ALERTAS_SIM_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="No se encontró tools/alertas_telegram/alertas_sim_24h.py",
        )
    if str(BASE_PROYECTO) not in sys.path:
        sys.path.insert(0, str(BASE_PROYECTO))
    try:
        from tools.alertas_telegram.alertas_sim_24h import enviar_alerta_simulada_24h

        semilla_final = seed if seed is not None else random.randint(1, 100_000)
        return enviar_alerta_simulada_24h(seed=semilla_final, enviar=True)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al enviar alerta simulada: {e}")


def _cargar_modulo_pred_sim():
    if str(ML_SIM_DIR) not in sys.path:
        sys.path.insert(0, str(ML_SIM_DIR))
    spec = importlib.util.spec_from_file_location("predecir_sim_24h", PREDECIR_SIM_PATH)
    if spec is None or spec.loader is None:
        raise HTTPException(status_code=500, detail="No se pudo cargar tools/ml_simulado/predecir_sim_24h.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@app.get("/api/simulacion/predicciones-24h")
def simulacion_predicciones_24h(
    horas: int = Query(24, ge=1, le=720),
    seed: int | None = Query(None),
    todos: bool = Query(True),
):
    if not PREDECIR_SIM_PATH.exists():
        raise HTTPException(status_code=404, detail="No se encontro tools/ml_simulado/predecir_sim_24h.py")
    mod = _cargar_modulo_pred_sim()
    semilla_final = seed if seed is not None else random.randint(1, 100_000)
    try:
        return mod.predecir_para_api(seed=semilla_final, horas_real=horas, todos=todos)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _cargar_modulo_simulador():
    spec = importlib.util.spec_from_file_location("simulador_nielol", SIMULADOR_PATH)
    if spec is None or spec.loader is None:
        raise HTTPException(status_code=500, detail="No se pudo cargar tools/simulador_de_datos/simular.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _a_iso_z(valor_ts) -> str:
    dt = datetime.fromisoformat(str(valor_ts))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@app.get("/api/simulacion/anual-temuco")
def simulacion_anual_temuco(
    nodo_id: str = NODO_DEFECTO,
    horas: int = Query(24, ge=1, le=8784),
    bucket_min: int = Query(5, ge=1, le=1440),
    seed: int | None = Query(None),
):
    if not SIMULADOR_PATH.exists() or not CSV_NIELOL_PATH.exists():
        raise HTTPException(status_code=404, detail="Archivos del simulador o CSV de Ñielol no encontrados")

    mod = _cargar_modulo_simulador()
    semilla_final = seed if seed is not None else random.randint(1, 100_000)

    if hasattr(mod, "construir_payload_simulacion"):
        raw = mod.construir_payload_simulacion(
            csv_path=CSV_NIELOL_PATH,
            horas_ventana=horas,
            bucket_min=bucket_min,
            seed=semilla_final,
        )
        serie_anual = [{**p, "t": _a_iso_z(p["t"])} for p in raw.get("serie_anual", [])]
        serie_24h = [
            {**p, "t": _a_iso_z(p["t"])} for p in raw.get("serie_24h", serie_anual[-24:])
        ]
        estado_raw = raw.get("estado", {})
        actual_raw = estado_raw.get("actual", serie_24h[-1] if serie_24h else {})
        prom_raw = estado_raw.get("promedio_24h", {})
        p25 = prom_raw.get("pm2_5")
        p10 = prom_raw.get("pm10")
        niveles = [n for n in (nivel(p25, LIM_PM25), nivel(p10, LIM_PM10)) if n is not None]
        cat = CATEGORIAS[max(niveles)] if niveles else CATEGORIAS[0]

        return {
            "simulado": True,
            "nodo_id": nodo_id,
            "fuente": raw.get("fuente", "Estación Ñielol, Temuco (simulación anual)"),
            "estado": {
                "nodo_id": nodo_id,
                "ultima_lectura": _a_iso_z(actual_raw.get("t")) if actual_raw.get("t") else None,
                "datos_vigentes": True,
                "horas_cubiertas_24h": estado_raw.get("horas_cubiertas_24h", len(serie_24h)),
                "actual": {
                    "pm2_5": actual_raw.get("pm2_5"),
                    "pm10": actual_raw.get("pm10"),
                    "temperatura": a_float(actual_raw.get("temperatura")),
                    "humedad": a_float(actual_raw.get("humedad")),
                },
                "promedio_24h": {"pm2_5": a_float(p25), "pm10": a_float(p10)},
                "categoria": {
                    "nombre": cat[0],
                    "color": cat[1],
                    "recomendacion": cat[2],
                },
            },
            "serie_24h": serie_24h,
            "serie_anual": serie_anual,
        }

    if hasattr(mod, "generar_simulacion_anual"):
        filas = mod.generar_simulacion_anual(CSV_NIELOL_PATH, seed=seed, anclar_a_ahora=True)
        serie_anual = [
            {
                "t": _a_iso_z(f["timestamp"]),
                "pm1_0": a_float(f.get("pm1_0")),
                "pm2_5": a_float(f.get("pm2_5")),
                "pm10": a_float(f.get("pm10")),
                "temperatura": a_float(f.get("temperatura")),
                "humedad": a_float(f.get("humedad")),
            }
            for f in filas
        ]
        serie_24h = serie_anual[-24:] if len(serie_anual) >= 24 else serie_anual
        p25 = round(sum(x["pm2_5"] for x in serie_24h if x["pm2_5"] is not None) / max(1, len(serie_24h)), 1)
        p10 = round(sum(x["pm10"] for x in serie_24h if x["pm10"] is not None) / max(1, len(serie_24h)), 1)
        niveles = [n for n in (nivel(p25, LIM_PM25), nivel(p10, LIM_PM10)) if n is not None]
        cat = CATEGORIAS[max(niveles)] if niveles else CATEGORIAS[0]
        actual = serie_24h[-1] if serie_24h else {"t": None, "pm2_5": None, "pm10": None, "temperatura": None, "humedad": None}

        return {
            "simulado": True,
            "nodo_id": nodo_id,
            "fuente": "Estación Ñielol, Temuco (1 año simulado en memoria)",
            "estado": {
                "nodo_id": nodo_id,
                "ultima_lectura": actual["t"],
                "datos_vigentes": True,
                "horas_cubiertas_24h": len(serie_24h),
                "actual": {
                    "pm2_5": actual["pm2_5"],
                    "pm10": actual["pm10"],
                    "temperatura": actual["temperatura"],
                    "humedad": actual["humedad"],
                },
                "promedio_24h": {"pm2_5": p25, "pm10": p10},
                "categoria": {
                    "nombre": cat[0],
                    "color": cat[1],
                    "recomendacion": cat[2],
                },
            },
            "serie_24h": serie_24h,
            "serie_anual": serie_anual,
        }

    raise HTTPException(status_code=500, detail="simular.py no expone generar_simulacion_anual ni construir_payload_simulacion")