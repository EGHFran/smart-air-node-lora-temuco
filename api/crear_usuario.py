import getpass
import os
import bcrypt
import pymysql
from dotenv import load_dotenv

load_dotenv()

ROLES_VALIDOS = {"admin", "investigador", "evaluador"}


def conectar():
    user = os.getenv("DB_USER_CAMPO") or os.getenv("DB_USER")
    password = os.getenv("DB_PASS_CAMPO") if os.getenv("DB_PASS_CAMPO") is not None else os.getenv("DB_PASS", "")
    return pymysql.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", 3306)),
        user=user,
        password=password,
        database=os.getenv("DB_NAME_CAMPO", "telemetria_campo"),
        charset="utf8mb4",
        autocommit=True,
    )


def main():
    print("=== Crear o actualizar usuario del panel ===")
    username = input("Usuario (ej: francisca, inv_norte, comision): ").strip().lower()
    if not username:
        print("El nombre de usuario no puede estar vacío.")
        return

    nombre = input("Nombre visible (ej: Francisca Fuentes): ").strip() or username
    rol = input("Rol [admin / investigador / evaluador] (por defecto evaluador): ").strip().lower() or "evaluador"
    if rol not in ROLES_VALIDOS:
        print("Rol inválido. Usa 'admin', 'investigador' o 'evaluador'.")
        return

    clave1 = getpass.getpass("Contraseña (mínimo 10 caracteres): ")
    clave2 = getpass.getpass("Repite la contraseña: ")
    if clave1 != clave2:
        print("Las contraseñas no coinciden.")
        return
    if len(clave1) < 10:
        print("Usa una contraseña de al menos 10 caracteres.")
        return

    hash_str = bcrypt.hashpw(clave1.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")

    conn = conectar()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO usuarios (username, nombre_completo, password_hash, rol, activo)
                VALUES (%s, %s, %s, %s, 1)
                ON DUPLICATE KEY UPDATE
                    nombre_completo = VALUES(nombre_completo),
                    password_hash = VALUES(password_hash),
                    rol = VALUES(rol),
                    activo = 1
                """,
                (username, nombre, hash_str, rol),
            )
        print(f"✅ Usuario '{username}' guardado con rol '{rol}' y contraseña cifrada.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()