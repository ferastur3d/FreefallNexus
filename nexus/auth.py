"""Cuentas de equipo: contraseñas scrypt y tokens de sesión con hash SHA-256."""
from __future__ import annotations

import hashlib
import re
import secrets

from .db import connect, one

ROLES = ("admin", "manager", "developer", "viewer")


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("La contraseña debe tener al menos 12 caracteres.")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + salt.hex() + "$" + dk.hex()


def verify_password(password: str, encoded: str) -> bool:
    try:
        _, salt, digest = encoded.split("$")
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
        return secrets.compare_digest(calc, digest)
    except Exception:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(user_id: int) -> str:
    token = secrets.token_urlsafe(40)
    with connect() as c:
        c.execute("INSERT INTO user_tokens(user_id,token_hash,label) VALUES(?,?,?)", (user_id, token_hash(token), "Inicio de sesión"))
    return token


def authenticate(token: str):
    if not token:
        return None
    u = one("""SELECT u.id,u.username,u.display_name,u.email,u.role,u.active,t.id token_id FROM user_tokens t
               JOIN users u ON u.id=t.user_id WHERE t.token_hash=?""", (token_hash(token),))
    if u and u["active"]:
        with connect() as c:
            c.execute("UPDATE user_tokens SET last_used=CURRENT_TIMESTAMP WHERE id=?", (u["token_id"],))
        return u
    return None


def create_user(username: str, password: str, display_name="", email="", role="developer") -> dict:
    if role not in ROLES:
        raise ValueError("Rol no válido.")
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,40}", username):
        raise ValueError("Usuario: 3-40 caracteres alfanuméricos, punto, guion o guion bajo.")
    ph = hash_password(password)
    with connect() as c:
        uid = c.execute("INSERT INTO users(username,display_name,email,password_hash,role) VALUES(?,?,?,?,?)",
                        (username, display_name, email, ph, role)).lastrowid
    return {"id": uid, "username": username, "display_name": display_name, "email": email, "role": role}
