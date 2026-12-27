from collections import OrderedDict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import auth
from app.main import app


@pytest.fixture
def staff_db(tmp_path, monkeypatch):
    db = create_engine(f"sqlite:///{tmp_path / 'staff.sqlite'}")
    auth.metadata.create_all(db)
    monkeypatch.setattr(auth, "engine", db)
    monkeypatch.setattr(auth, "_attempts", OrderedDict())
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    yield db
    db.dispose()


@pytest.fixture
def staff_client(staff_db):
    # Exercise the real cookie and permission checks in the workflow tests too.
    credentials = dict(username="desk", password="test account for workflow")
    auth.create_user(auth.NewUser(**credentials, role="supervisor"))
    client = TestClient(app, headers={"X-NDR-Request": "1"})
    assert client.post("/api/auth/login", json=credentials).status_code == 200
    yield client
    client.close()
