from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta

from . import db

PERMS = {
    "ops": {"ticket.view_own", "ticket.view_queue", "ticket.approve", "ticket.edit", "ticket.reject",
            "evidence.view", "shipment.lookup", "chat.use", "pii.reveal"},
    "supervisor": {"ticket.view_own", "ticket.view_queue", "ticket.view_all", "ticket.approve", "ticket.edit",
                   "ticket.reject", "ticket.reassign", "evidence.view", "shipment.lookup", "chat.use",
                   "audit.view", "dashboard.view", "pii.reveal"},
    "admin": {"user.manage", "telegram.link", "procedures.manage", "audit.view", "chat.use"},
}


class Forbidden(PermissionError):
    pass


def require(user: dict | None, perm: str):
    if not user or not user.get("active", 1):
        raise Forbidden("not signed in")
    if perm not in PERMS.get(user["role"], set()):
        db.audit(user["username"], user["role"], "DENIED", None, perm)
        raise Forbidden(f"role '{user['role']}' may not '{perm}'")


def can(user: dict | None, perm: str) -> bool:
    return bool(user) and perm in PERMS.get(user["role"], set())


def hash_pw(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 240_000)
    return f"pbkdf2${salt.hex()}${h.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 240_000)
    return hmac.compare_digest(calc.hex(), h)


def login(username: str, pw: str) -> dict | None:
    c = db.connect()
    u = c.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
    if not u or not u["active"]:
        db.audit(username, "-", "LOGIN_FAIL", None, "unknown or inactive user")
        return None
    if u["locked_until"] and u["locked_until"] > db.now():
        db.audit(username, u["role"], "LOGIN_LOCKED")
        return None
    if not check_pw(pw, u["pw_hash"]):
        failed = u["failed"] + 1
        lock = (datetime.now().astimezone() + timedelta(minutes=10)).isoformat(timespec="seconds") if failed >= 5 else None
        with db.tx() as t:
            t.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0 if lock else failed, lock, u["id"]))
        db.audit(username, u["role"], "LOGIN_FAIL")
        return None
    with db.tx() as t:
        t.execute("UPDATE users SET failed=0, locked_until=NULL WHERE id=?", (u["id"],))
    db.audit(u["username"], u["role"], "LOGIN")
    return {k: u[k] for k in ("id", "username", "full_name", "email", "role", "active")}


def create_user(actor: dict | None, username: str, full_name: str, email: str, role: str, pw: str):
    if actor is not None:
        require(actor, "user.manage")
    if role not in PERMS:
        raise ValueError("unknown role")
    if len(pw) < 10:
        raise ValueError("password must be at least 10 characters")
    with db.tx() as t:
        t.execute("INSERT INTO users(username,full_name,email,role,pw_hash) VALUES(?,?,?,?,?)",
                  (username.strip().lower(), full_name, email, role, hash_pw(pw)))
    db.audit(actor["username"] if actor else "setup", actor["role"] if actor else "-", "USER_CREATE", None,
             {"user": username, "role": role})


def set_active(actor: dict, username: str, active: bool):
    require(actor, "user.manage")
    with db.tx() as t:
        t.execute("UPDATE users SET active=? WHERE username=?", (1 if active else 0, username))
    db.audit(actor["username"], actor["role"], "USER_ACTIVE" if active else "USER_DISABLE", None, username)


def set_role(actor: dict, username: str, role: str):
    require(actor, "user.manage")
    if role not in PERMS:
        raise ValueError("unknown role")
    with db.tx() as t:
        t.execute("UPDATE users SET role=? WHERE username=?", (role, username))
    db.audit(actor["username"], actor["role"], "USER_ROLE", None, {"user": username, "role": role})
