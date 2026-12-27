"""Staff access for the operations desk. Evaluation clients have a separate API."""
import hashlib
import os
import secrets
import time
from collections import OrderedDict
from threading import Lock
from typing import Literal

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, String, Table, or_, select
from sqlalchemy.exc import IntegrityError

from .db import engine, metadata

Role = Literal["agent", "supervisor", "admin"]
PERMISSIONS = {
    "agent": ["cases"],
    "supervisor": ["cases", "analytics"],
    "admin": ["cases", "analytics", "users"],
}
COOKIE = "ndr_session"
TTL = 8 * 3600
users = Table(
    "staff_users", metadata,
    Column("id", Integer, primary_key=True),
    Column("username", String(48), unique=True, nullable=False),
    Column("password_hash", String, nullable=False),
    Column("role", String(16), nullable=False),
    Column("enabled", Boolean, nullable=False, default=True),
)
sessions = Table(
    "staff_sessions", metadata,
    Column("digest", String(64), primary_key=True),
    Column("user_id", ForeignKey(users.c.id), nullable=False, index=True),
    Column("expires", Float, nullable=False, index=True),
)
PUBLIC = (users.c.id, users.c.username, users.c.role, users.c.enabled)
panel_sessions = Table(
    "panel_sessions", metadata,
    Column("digest", String(64), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("expires", Float, nullable=False, index=True),
)
security = Table(
    "staff_security", metadata,
    Column("user_id", ForeignKey(users.c.id), primary_key=True),
    Column("must_change", Boolean, nullable=False, default=False),
)


class PanelChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,47}$")
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize(cls, value):
        return value.lower()


class ChangePassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: SecretStr = Field(min_length=15, max_length=128)


class NewUser(Credentials):
    role: Role


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role | None = None
    enabled: bool | None = Field(None, strict=True)
    password: SecretStr | None = None


def hash_password(password: SecretStr):
    value = password.get_secret_value()
    if not 15 <= len(value) <= 128 or not value.strip():
        raise HTTPException(422, "Use a password of 15 to 128 characters.")
    return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=2, lanes=1,
                    memory_cost=19456).derive_phc_encoded(value.encode())


# Use the same verification work for unknown and disabled accounts.
_dummy = hash_password(SecretStr(secrets.token_urlsafe(32)))
_attempts = OrderedDict()
_lock = Lock()


def throttle(request, username):
    # Single-worker pilot. Bound memory even when many unknown names are submitted.
    now = time.monotonic()
    host = request.client.host if request.client else "local"
    with _lock:
        limits = [(("ip", host), 60)]
        if username is not None:
            limits.append((("user", username), 10))
        for key, limit in limits:
            start, count = _attempts.get(key, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            if count >= limit:
                raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.")
            _attempts[key] = start, count + 1
            _attempts.move_to_end(key)
            if len(_attempts) > 4096:
                _attempts.popitem(last=False)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def check_write(request: Request):
    if request.method in ("GET", "HEAD"):
        return
    origin = request.headers.get("origin")
    if (request.headers.get("x-ndr-request") != "1"
            or (origin and origin != f"{request.url.scheme}://{request.headers.get('host')}")):
        raise HTTPException(403, "Use the NDR Rescue dashboard for this request.")


def profile(conn, row):
    temporary = bool(conn.scalar(select(security.c.must_change).where(security.c.user_id == row.id)))
    return {**{c.name: getattr(row, c.name) for c in PUBLIC}, "must_change": temporary,
            "permissions": [] if temporary else PERMISSIONS[row.role]}


def panel_enabled():
    return os.getenv("SANDBOX_ROLE_PICKER") == "1"


def panel_profile(role):
    # These identities cannot be confused with personal accounts in desk history.
    return {"id": None, "username": f"Panel {role}", "role": role, "panel": True,
            "enabled": True, "must_change": False, "permissions": PERMISSIONS[role]}


def session_user(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    with engine.connect() as conn:
        if token.startswith("panel_") and panel_enabled():
            role = conn.scalar(select(panel_sessions.c.role).where(
                panel_sessions.c.digest == digest(token), panel_sessions.c.expires > time.time()))
            if role in PERMISSIONS:
                check_write(request)
                return panel_profile(role)
        row = conn.execute(select(*PUBLIC).select_from(users.join(sessions)).where(
            sessions.c.digest == digest(token), sessions.c.expires > time.time(),
            users.c.enabled.is_(True))).first()
        if not row or row.role not in PERMISSIONS:
            raise HTTPException(401, "Sign in to continue.")
        check_write(request)
        return profile(conn, row)


def current_user(user=Depends(session_user)):
    if user["must_change"]:
        raise HTTPException(403, "Replace your temporary password first.")
    return user


def require(permission):
    def authorized(user=Depends(current_user)):
        if permission not in user["permissions"]:
            raise HTTPException(403, "Your role cannot perform this action.")
        return user
    return authorized


class StaffRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def run(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                # The default 422 body may echo a password or a malformed JSON body.
                raise HTTPException(422, "Check username, password and account details.") from None
            response.headers["Cache-Control"] = "no-store"
            return response
        return run


router = APIRouter(prefix="/api/auth", route_class=StaffRoute)
admin = require("users")
management = APIRouter(prefix="/api/admin/users", route_class=StaffRoute, dependencies=[Depends(admin)])


def clear_sessions(conn, request):
    previous = digest(request.cookies.get(COOKIE, ""))
    for table in (sessions, panel_sessions):
        conn.execute(table.delete().where(or_(table.c.expires <= time.time(), table.c.digest == previous)))


def set_cookie(response, token):
    response.set_cookie(COOKIE, token, max_age=TTL, path="/api", httponly=True,
                        secure=os.getenv("COOKIE_SECURE") == "1", samesite="strict")


@router.get("/panel")
def panel_options():
    return {"enabled": panel_enabled()}


@router.post("/panel", dependencies=[Depends(check_write)])
def select_role(body: PanelChoice, request: Request, response: Response):
    if not panel_enabled():
        raise HTTPException(403, "Panel access is disabled.")
    throttle(request, None)
    token = "panel_" + secrets.token_urlsafe(32)
    with engine.begin() as conn:
        clear_sessions(conn, request)
        conn.execute(panel_sessions.insert().values(digest=digest(token), role=body.role,
                                                     expires=time.time() + TTL))
    set_cookie(response, token)
    return panel_profile(body.role)


@router.post("/login", dependencies=[Depends(check_write)])
def login(body: Credentials, request: Request, response: Response):
    throttle(request, body.username)
    with engine.connect() as conn:
        row = conn.execute(select(users).where(users.c.username == body.username)).first()
    denied = HTTPException(401, "Invalid username or password.")
    try:
        Argon2id.verify_phc_encoded(body.password.get_secret_value().encode(),
                                    row.password_hash if row else _dummy)
    except (InvalidKey, ValueError):
        raise denied from None
    if not row or not row.enabled or row.role not in PERMISSIONS:
        raise denied
    token = secrets.token_urlsafe(32)
    now = time.time()
    with engine.begin() as conn:
        clear_sessions(conn, request)
        # Recheck after verification in case an administrator changed this account.
        live = conn.execute(select(users).where(users.c.id == row.id).with_for_update()).first()
        if live != row:
            raise denied
        conn.execute(sessions.insert().values(digest=digest(token), user_id=row.id, expires=now + TTL))
        staff = profile(conn, row)
    set_cookie(response, token)
    return staff


@router.get("/me")
def me(user=Depends(session_user)):
    return user


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(session_user)):
    with engine.begin() as conn:
        clear_sessions(conn, request)
    clear_cookie(response)
    return {"signed_out": True}


def clear_cookie(response):
    response.delete_cookie(COOKIE, path="/api", secure=os.getenv("COOKIE_SECURE") == "1",
                           httponly=True, samesite="strict")


def revoke_access(conn, user_id, *, temporary=None):
    conn.execute(sessions.delete().where(sessions.c.user_id == user_id))
    if temporary is not None:
        conn.execute(security.delete().where(security.c.user_id == user_id))
        if temporary:
            conn.execute(security.insert().values(user_id=user_id, must_change=True))


def matches(password, encoded):
    try:
        Argon2id.verify_phc_encoded(password.get_secret_value().encode(), encoded)
        return True
    except (InvalidKey, ValueError):
        return False


def reauthenticate(conn, request, user, password):
    throttle(request, user["username"])
    # Serialize with resets. Recheck the session inside this transaction.
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    encoded = conn.scalar(select(users.c.password_hash).select_from(users.join(sessions)).where(
        users.c.id == user["id"], users.c.enabled.is_(True), sessions.c.expires > time.time(),
        sessions.c.digest == digest(request.cookies[COOKIE])).with_for_update())
    if not encoded or not matches(password, encoded):
        raise HTTPException(403, "Check your current password.")
    return encoded


def replace_password(conn, user_id, encoded, password):
    if matches(password, encoded):
        raise HTTPException(422, "Choose a different password.")
    conn.execute(users.update().where(users.c.id == user_id).values(password_hash=hash_password(password)))
    revoke_access(conn, user_id, temporary=False)


@router.post("/change-password")
def change_password(body: ChangePassword, request: Request, response: Response, user=Depends(session_user)):
    if user.get("panel"):
        raise HTTPException(403, "Panel roles have no personal password.")
    with engine.begin() as conn:
        encoded = reauthenticate(conn, request, user, body.current_password)
        replace_password(conn, user["id"], encoded, body.new_password)
    clear_cookie(response)
    return {"changed": True}


@management.get("")
def list_users():
    with engine.connect() as conn:
        return conn.execute(select(*PUBLIC).order_by(users.c.username)).mappings().all()


@management.post("", status_code=201)
def add_staff(body: NewUser):
    return create_user(body, temporary=True)


def create_user(body: NewUser, *, temporary=False):
    try:
        with engine.begin() as conn:
            result = conn.execute(users.insert().values(username=body.username, role=body.role,
                                  password_hash=hash_password(body.password)))
            user_id = result.inserted_primary_key[0]
            if temporary:
                conn.execute(security.insert().values(user_id=user_id, must_change=True))
            return conn.execute(select(*PUBLIC).where(users.c.id == user_id)).mappings().one()
    except IntegrityError:
        raise HTTPException(409, "This username is already in use.") from None


@management.patch("/{user_id}")
def edit_user(user_id: int, body: Changes, actor=Depends(admin)):
    changes = body.model_dump(exclude_none=True, exclude={"password"})
    if user_id == actor["id"] and changes:
        raise HTTPException(409, "Another admin must change your role or access.")
    if body.password is not None:
        if user_id == actor["id"]:
            raise HTTPException(409, "Use Change password to update your own password.")
        changes["password_hash"] = hash_password(body.password)
    if not changes:
        raise HTTPException(422, "Choose a change first.")
    with engine.begin() as conn:
        # Serialize access changes, including two admins attempting to disable each other.
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        if not actor.get("panel"):
            current = conn.execute(select(users.c.id).where(users.c.id == actor["id"],
                users.c.enabled.is_(True), users.c.role == "admin").with_for_update()).first()
            if not current:
                raise HTTPException(403, "Administrator access required.")
        elif (body.enabled is False or body.role in ("supervisor", "agent")):
            enabled_admins = conn.scalars(select(users.c.id).where(
                users.c.enabled.is_(True), users.c.role == "admin").with_for_update()).all()
            if enabled_admins == [user_id]:
                raise HTTPException(409, "Keep at least one personal administrator enabled.")
        changed = conn.execute(users.update().where(users.c.id == user_id).values(**changes))
        if not changed.rowcount:
            raise HTTPException(404, "Unknown staff account.")
        revoke_access(conn, user_id, temporary=True if body.password is not None else None)
        return conn.execute(select(*PUBLIC).where(users.c.id == user_id)).mappings().one()
