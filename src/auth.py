"""Users, roles and password hashing (PBKDF2-SHA256). No users and no WILDID_PASSWORD = open mode (flagged in the UI)."""
import hashlib
import hmac
import os
import secrets
from contextlib import closing
from datetime import datetime

from src import profile_db as db

ROLES = ("admin", "officer", "viewer")
PERMISSIONS = {
    "admin": {"view_coordinates", "review_identity", "approve_alert", "manage_cameras", "run_detection", "edit_species",
              "manage_users", "edit_settings", "export_data", "manage_gallery"},
    "officer": {"view_coordinates", "review_identity", "approve_alert", "manage_cameras", "run_detection", "export_data", "manage_gallery"},
    "viewer": set(),
}
ITERATIONS = 200_000


def can(role, action):
    return action in PERMISSIONS.get(role or "viewer", set())


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, digest = stored.split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(test.hex(), digest)
    except (ValueError, AttributeError):
        return False


def users_exist(path=None):
    return bool(db._rows("SELECT 1 FROM users WHERE active=1 LIMIT 1", path=path))


def create_user(username, password, role="viewer", path=None):
    username = username.strip()
    if not username or len(password) < 8:
        raise ValueError("Username required and password must be at least 8 characters")
    if role not in ROLES:
        raise ValueError(f"Role must be one of {ROLES}")
    with closing(db.get_connection(path)) as con, con:
        if con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            raise ValueError("Username already exists")
        con.execute("INSERT INTO users (username, password_hash, role, created) VALUES (?,?,?,?)",
                    (username, hash_password(password), role, datetime.now().astimezone().isoformat()))


def authenticate(username, password, path=None):
    """Returns the role, or None. Verifies against a dummy hash for unknown users so timing does not reveal usernames."""
    rows = db._rows("SELECT * FROM users WHERE username=? AND active=1", (username.strip(),), path)
    stored = rows[0]["password_hash"] if rows else hash_password("x", b"0" * 16)
    ok = verify_password(password, stored)
    return rows[0]["role"] if rows and ok else None


def list_users(path=None):
    return db._rows("SELECT username, role, active, created FROM users ORDER BY username", path=path)


def set_user(username, role=None, active=None, password=None, path=None):
    """Update a user. The change is rolled back if it would leave the system without an active administrator."""
    if role and role not in ROLES:
        raise ValueError("Bad role")
    if password and len(password) < 8:
        raise ValueError("Password must be at least 8 characters")
    with closing(db.get_connection(path)) as con:
        try:
            if not con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                raise ValueError("No such user")
            had_admin = con.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone()
            if role:
                con.execute("UPDATE users SET role=? WHERE username=?", (role, username))
            if active is not None:
                con.execute("UPDATE users SET active=? WHERE username=?", (int(active), username))
            if password:
                con.execute("UPDATE users SET password_hash=? WHERE username=?", (hash_password(password), username))
            if had_admin and not con.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
                raise ValueError("At least one active administrator is required")
            con.commit()
        except Exception:
            con.rollback()
            raise


# legacy single shared password (WILDID_PASSWORD), used only while no users exist
def password_ok(entered, expected=None):
    expected = os.getenv("WILDID_PASSWORD") if expected is None else expected
    if not expected:
        return True
    return hmac.compare_digest(str(entered or "").encode(), expected.encode())


def password_required():
    return bool(os.getenv("WILDID_PASSWORD"))
