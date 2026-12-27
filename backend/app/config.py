"""Check the deployment profile before opening a database or starting workers."""
import os
import re
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

ROOT = Path(__file__).resolve().parents[1]


def load_environment():
    # An explicit production process must never inherit local sandbox defaults.
    if os.getenv("APP_ENV") != "production":
        load_dotenv(ROOT / ".env")
    if os.getenv("APP_ENV") == "production" and os.getenv("RAILWAY_PUBLIC_DOMAIN"):
        # Also applies to the staff-management and sync CLI inside the container.
        os.environ.setdefault("PUBLIC_HOST", os.environ["RAILWAY_PUBLIC_DOMAIN"])


def production_errors(env):
    """Return setting names and constraints only. Never include secret values."""
    errors = []
    for name, expected in (("APP_ENV", "production"), ("COOKIE_SECURE", "1")):
        if env.get(name) != expected:
            errors.append(f"Set {name}={expected}")
    if env.get("WEB_CONCURRENCY", "1") != "1":
        errors.append("Use one worker for the pilot (WEB_CONCURRENCY=1)")
    if not env.get("TMS_API_KEY", "").strip():
        errors.append("Provide TMS_API_KEY")
    for name in ("AUTO_OUTREACH", "EVAL_ENABLED"):
        if env.get(name) not in ("0", "1"):
            errors.append(f"Choose {name}=0 or 1")
    host = env.get("PUBLIC_HOST", "")
    if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                                  for part in host.split(".")):
        errors.append("Set PUBLIC_HOST to one lowercase hostname without a scheme or port")
    try:
        Fernet(env.get("ADDRESS_KEY", "").encode())
    except ValueError:
        errors.append("Provide a valid, stable Fernet ADDRESS_KEY")
    try:
        url = make_url(env.get("DATABASE_URL", ""))
        if not url.database or (url.get_backend_name() == "sqlite" and
                                (not Path(url.database).is_absolute() or url.query.get("mode") == "memory")):
            raise ValueError
    except (ArgumentError, ValueError):
        errors.append("Set DATABASE_URL to a persistent database (absolute path for SQLite)")
    for name in ("REMINDER_AFTER_SECONDS", "ESCALATE_AFTER_SECONDS"):
        try:
            if int(env.get(name, "1800")) < 1:
                raise ValueError
        except ValueError:
            errors.append(f"Set {name} to positive whole seconds")
    return errors


def load_settings():
    load_environment()
    mode = os.getenv("APP_ENV", "development")
    if mode not in ("development", "production"):
        raise RuntimeError("APP_ENV must be development or production")
    if mode == "production":
        errors = production_errors(os.environ)
        if errors:
            raise RuntimeError("Invalid production settings. " + ". ".join(errors))
    return mode


if __name__ == "__main__":
    load_environment()
    issues = production_errors(os.environ)
    if issues:
        raise SystemExit("\n".join(issues))
    print("Production configuration passed. Network, storage and TLS still need host checks.")
