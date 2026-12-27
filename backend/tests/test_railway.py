"""Offline checks for the one-service deployment entry point."""
import os
import subprocess
import sys

import pytest
from cryptography.fernet import Fernet

from app import railway
from app.config import ROOT


def test_railway_refuses_ephemeral_storage(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:////data/queue.sqlite")
    monkeypatch.delenv("RAILWAY_VOLUME_MOUNT_PATH", raising=False)
    with pytest.raises(SystemExit, match="volume"):
        railway.run()


def test_railway_fresh_install_and_restart(tmp_path):
    (tmp_path / "index.html").write_text("dashboard", encoding="utf-8")
    env = {**os.environ, "APP_ENV": "production", "COOKIE_SECURE": "1", "AUTO_OUTREACH": "0",
           "WEB_CONCURRENCY": "1", "TMS_API_KEY": "simulated", "EVAL_ENABLED": "0",
           "ADDRESS_KEY": Fernet.generate_key().decode(),
           "RAILWAY_PUBLIC_DOMAIN": "pilot.up.railway.app",
           "DATABASE_URL": f"sqlite:///{tmp_path / 'railway.sqlite'}"}
    env.pop("PUBLIC_HOST", None)
    script = """
from pathlib import Path
import sys
from fastapi.testclient import TestClient
from app import db, main, railway, sync
from app.eval_api import PREFIX
from app.evaluate import FakeTMS, KEY, MONDAY
from app.replies import COPY

def fixture_sync():
    assert sys.argv[2] == 'first', 'Unexpected repeat import'
    db.save_snapshot([])

sync.main = fixture_sync
app = railway.prepare(Path(sys.argv[1]))
with TestClient(app, base_url='http://pilot.up.railway.app') as client:
    assert db.get_snapshot()['updated_at']
    probe = {'Host':'healthcheck.railway.app'}
    assert client.get('/api/health', headers=probe).status_code == 200
    assert client.get('/api/cases', headers=probe).status_code == 400
    assert client.get('/api/health').status_code == 400
    client.headers['X-Forwarded-Proto'] = 'https'
    assert client.get('/api/health').status_code == 200
    assert client.get('/api/cases').status_code == 401
    assert client.get('/api/cases').headers['cache-control'] == 'no-store'
    assert client.get('/api/health', headers={'Host':'other.example'}).status_code == 400
    assert client.get('/').text == 'dashboard'
    assert client.get('/').headers['x-frame-options'] == 'DENY'
    assert client.get('/.env').status_code == 404
    if sys.argv[2] == 'first':
        assert main.evaluation is None
        assert client.post(PREFIX, json={}).status_code in (404, 405)
    else:
        # The grader supplies its own TMS credentials and has no staff cookie.
        fake = FakeTMS('A1', 'CUSTOMER_NOT_REACHABLE', 'en', 'Pune')
        main.evaluation.client = fake.client
        main.evaluation.today = lambda: MONDAY
        main.evaluation.infer = lambda _: None
        invalid = client.post(PREFIX, json={'tms_api_key': KEY})
        assert invalid.status_code == 422 and KEY not in invalid.text
        start = client.post(PREFIX, json={'awb': 'A1', 'tms_api_key': KEY})
        assert start.status_code == 200 and KEY not in start.text
        cid = start.json()['conversation_id']
        assert cid and start.json() == {'conversation_id': cid, 'messages': [{'text': COPY['start'][0]}]}
        turn = client.post(f'{PREFIX}/{cid}/messages', json={'text': 'tomorrow evening'})
        assert turn.status_code == 200 and turn.headers['cache-control'] == 'no-store'
        expected = COPY['confirm'][0].format(day='2026-12-22', slot='evening')
        assert turn.json() == {'messages': [{'text': expected}]}
        assert client.get('/api/cases').status_code == 401
"""
    for attempt in ("first", "restart"):
        env["EVAL_ENABLED"] = "1" if attempt == "restart" else "0"
        subprocess.run([sys.executable, "-c", script, str(tmp_path), attempt], cwd=ROOT,
                       env=env, timeout=45, check=True)
