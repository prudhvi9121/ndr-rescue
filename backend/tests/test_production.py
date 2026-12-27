"""Production smoke tests never use the operator's database, TMS key or sessions."""
import os
import subprocess
import sys

import pytest
from cryptography.fernet import Fernet

from app.config import ROOT, production_errors


@pytest.fixture
def settings(tmp_path):
    return dict(APP_ENV="production", PUBLIC_HOST="desk.example.org", COOKIE_SECURE="1",
                AUTO_OUTREACH="0", EVAL_ENABLED="0", TMS_API_KEY="simulated",
                ADDRESS_KEY=Fernet.generate_key().decode(),
                DATABASE_URL=f"sqlite:///{tmp_path / 'pilot.sqlite'}")


@pytest.mark.parametrize(("key", "invalid"), [
    ("APP_ENV", "prod"), ("COOKIE_SECURE", "0"), ("PUBLIC_HOST", "*"),
    ("PUBLIC_HOST", "https://desk.example.org"), ("TMS_API_KEY", " "),
    ("ADDRESS_KEY", "invalid"), ("DATABASE_URL", "sqlite:///:memory:"),
    ("DATABASE_URL", "sqlite:///local.sqlite"), ("DATABASE_URL", ""),
    ("REMINDER_AFTER_SECONDS", "0"), ("ESCALATE_AFTER_SECONDS", "abc"),
    ("AUTO_OUTREACH", "yes"), ("EVAL_ENABLED", "true"), ("EVAL_ENABLED", ""),
    ("WEB_CONCURRENCY", "2"),
])
def test_invalid_settings(settings, key, invalid):
    assert not production_errors(settings)
    errors = production_errors({**settings, key: invalid})
    assert len(errors) == 1 and key in errors[0]
    assert settings["ADDRESS_KEY"] not in errors[0]


def test_production_startup(settings):
    # A fresh process exercises import-time configuration and actual session cookies.
    env = {**os.environ, **settings, "WEB_CONCURRENCY": "1",
           "REMINDER_AFTER_SECONDS": "1800", "ESCALATE_AFTER_SECONDS": "1800"}
    script = """
from fastapi.testclient import TestClient
from app import auth, main
from app.db import engine, metadata
assert main.production and main.evaluation is None
assert not engine.url.database.endswith('queue.sqlite')
metadata.create_all(engine)
user = dict(username='pilot', password='a temporary test passphrase')
auth.create_user(auth.NewUser(**user, role='agent'))
host = 'https://desk.example.org'
with TestClient(main.app, base_url=host, headers={'Origin': host, 'X-NDR-Request':'1'}) as api:
    assert api.get('/api/health').status_code == 200
    assert api.get('http://desk.example.org/api/health').status_code == 400
    assert api.get('https://other.example.org/api/health').status_code == 400
    assert api.get('/openapi.json').status_code == 404
    assert api.post('/api/eval/conversations').status_code == 404
    assert api.get('/api/cases').status_code == 401
    login = api.post('/api/auth/login', json=user)
    assert login.status_code == 200 and 'Secure' in login.headers['set-cookie']
    assert api.get('/api/cases').status_code == 200
    assert api.get('/api/admin/users').status_code == 403
    assert api.get('/api/analytics').status_code == 403
    assert api.post('/api/auth/logout', headers={'Origin':'https://other.example.org'}).status_code == 403
    assert 'Secure' in api.post('/api/auth/logout').headers['set-cookie']
    assert api.get('/api/auth/me').status_code == 401
"""
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, timeout=45, check=True)
    env.pop("EVAL_ENABLED")
    bad = subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT,
                         env=env, timeout=30, capture_output=True, text=True)
    assert bad.returncode != 0 and "EVAL_ENABLED" in bad.stderr
    assert settings["ADDRESS_KEY"] not in bad.stderr
