import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import accounts, analytics, archive, auth, conversations, db, main, timeline

LOGIN = "/api/auth/login"
ME = "/api/auth/me"
LOGOUT = "/api/auth/logout"
USERS = "/api/admin/users"
PASSWORD = "a unique test passphrase"
HEADER = {"X-NDR-Request": "1"}
CHANGE = "/api/auth/change-password"
ISSUE = "/api/auth/recovery-code"
RESET = "/api/auth/reset-password"
PANEL = "/api/auth/panel"
NEW = "replacement password for tests"


def credentials(name):
    return {"username": name, "password": PASSWORD}


@pytest.fixture
def api(staff_db, monkeypatch):
    for module in (analytics, archive, main, conversations, accounts, timeline):
        monkeypatch.setattr(module, "engine", staff_db)
    monkeypatch.setattr(main, "get_snapshot", lambda: db.get_snapshot(staff_db))
    monkeypatch.setattr(analytics, "reconcile", lambda engine: {"verified": 0})
    return TestClient(main.app, headers=HEADER)


def sign_in(api, role="admin"):
    auth.create_user(auth.NewUser(**credentials(role), role=role))
    response = api.post(LOGIN, json=credentials(role.upper()))
    assert response.status_code == 200
    return response


def test_signed_out_cannot_read_or_change_operations(api):
    assert api.get("/api/health").json() == {"status": "ok"}
    for url in (ME, USERS, "/api/cases", "/api/outreach", "/api/analytics",
                "/api/conversations", "/api/conversations/N1", "/api/history/conversations",
                "/api/history/conversations/N1", "/api/shipments/A1/timeline"):
        assert api.get(url).status_code == 401, url
    for url in (LOGOUT, USERS, "/api/analytics/refresh", "/api/shipments/A1/timeline/refresh", *(
            "/api/conversations/N1" + path for path in
            ("", "/messages", "/desk", "/payment-status", "/retry", "/address"))):
        assert api.post(url, json={}).status_code == 401, url
    assert api.patch(USERS + "/1", json={"role": "admin"}).status_code == 401


@pytest.mark.parametrize("role", ["agent", "supervisor", "admin"])
def test_access_matrix(api, role):
    profile = sign_in(api, role).json()
    assert api.get(ME).json() == profile
    assert profile["role"] == role
    for path in ("cases", "outreach", "conversations", "history/conversations"):
        assert api.get("/api/" + path).status_code == 200
    assert api.get("/api/shipments/A1/timeline").status_code == 404
    assert api.post("/api/shipments/A1/timeline/refresh").status_code == 404
    # A valid desk request reaches the handler, with no such chat in our empty fixture.
    assert api.post("/api/conversations/N1/desk", json={"revision": 0, "action": "takeover"}).status_code == 404
    analytics_status = 403 if role == "agent" else 200
    assert api.get("/api/analytics").status_code == analytics_status
    assert api.post("/api/analytics/refresh").status_code == analytics_status
    assert api.get(USERS).status_code == (200 if role == "admin" else 403)
    if role != "admin":
        assert api.post(USERS, json={**credentials("other"), "role": "admin"}).status_code == 403
        assert api.patch(USERS + "/1", json={"role": "admin"}).status_code == 403


def test_cookie_storage_rotation_expiry_and_logout(api, staff_db):
    login = sign_in(api)
    cookie = login.headers["set-cookie"].lower()
    assert all(field in cookie for field in ("httponly", "samesite=strict", "path=/api", "max-age=28800"))
    assert login.headers["cache-control"] == "no-store"
    token = api.cookies[auth.COOKIE]
    with staff_db.connect() as conn:
        hashed = conn.scalar(select(auth.users.c.password_hash))
        assert hashed.startswith("$argon2id$") and PASSWORD not in hashed
        assert conn.scalar(select(auth.sessions.c.digest)) == auth.digest(token) != token
    assert "password" not in login.text + api.get(USERS).text
    assert api.post(LOGIN, json=credentials("admin")).status_code == 200
    assert token != api.cookies[auth.COOKIE]
    old = TestClient(main.app)
    old.cookies.set(auth.COOKIE, token)
    assert old.get(ME).status_code == 401
    old.cookies.set(auth.COOKIE, api.cookies[auth.COOKIE])
    assert api.post(LOGOUT).status_code == 200 and auth.COOKIE not in api.cookies
    assert old.get(ME).status_code == 401
    assert api.post(LOGIN, json=credentials("admin")).is_success
    with staff_db.begin() as conn:
        conn.execute(auth.sessions.update().values(expires=0))
    assert api.get(ME).status_code == 401


def test_secure_cookie_and_write_guards(api, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "1")
    api.base_url = "https://testserver"
    assert "Secure" in sign_in(api).headers["set-cookie"]
    api.headers.pop("X-NDR-Request")
    assert api.post(LOGIN, json=credentials("admin")).status_code == 403
    assert api.post(LOGOUT).status_code == 403
    assert api.post("/api/analytics/refresh").status_code == 403
    assert api.post("/api/conversations/N1").status_code == 403
    assert api.patch(USERS + "/1", json={"password": PASSWORD}).status_code == 403
    assert api.post(LOGOUT, headers={**HEADER, "Origin": "https://other.example"}).status_code == 403
    assert api.post(LOGOUT, headers={**HEADER, "Origin": "https://testserver"}).is_success


def test_invalid_credentials_and_throttling(api):
    auth.create_user(auth.NewUser(**credentials("staff"), role="agent"))
    unknown = api.post(LOGIN, json=credentials("unknown"))
    assert unknown.status_code == 401
    for _ in range(10):
        bad = api.post(LOGIN, json={"username": "staff", "password": "invalid"})
        assert bad.status_code == 401 and bad.json() == unknown.json()
    assert api.post(LOGIN, json=credentials("STAFF")).status_code == 429
    assert auth.COOKIE not in api.cookies


def test_changes_revoke_all_sessions_and_prevent_self_lockout(api):
    me = sign_in(api).json()
    body = {**credentials("team.member"), "role": "supervisor"}
    created = api.post(USERS, json=body)
    assert created.status_code == 201 and "password" not in created.text
    assert api.post(USERS, json={**body, "username": "TEAM.MEMBER"}).status_code == 409
    member = USERS + "/" + str(created.json()["id"])
    other = TestClient(main.app, headers=HEADER)
    second = TestClient(main.app, headers=HEADER)
    for session in (other, second):
        assert session.post(LOGIN, json=credentials("team.member")).is_success
    assert api.patch(member, json={"role": "agent"}).is_success
    for session in (other, second):
        assert session.get(ME).status_code == 401
    assert other.post(LOGIN, json=credentials("team.member")).json()["role"] == "agent"
    assert api.patch(member, json={"enabled": False}).is_success
    assert other.get(ME).status_code == 401
    assert other.post(LOGIN, json=credentials("team.member")).status_code == 401
    assert api.patch(member, json={"enabled": True}).is_success
    assert other.post(LOGIN, json=credentials("team.member")).is_success
    replacement = "changed testing passphrase"
    assert api.patch(member, json={"password": replacement}).is_success
    assert other.get(ME).status_code == 401
    assert other.post(LOGIN, json=credentials("team.member")).status_code == 401
    assert other.post(LOGIN, json=dict(username="team.member", password=replacement)).is_success
    for body in ({"role": "agent"}, {"enabled": False}):
        assert api.patch(USERS + "/" + str(me["id"]), json=body).status_code == 409


def test_no_password_echo_or_untrusted_roles(api):
    invalid = api.post(LOGIN, json={**credentials("admin"), "role": "admin"})
    assert invalid.status_code == 422 and PASSWORD not in invalid.text
    sign_in(api)
    for value in ({"role": "owner"}, {"username": "bad name"}, {"password": "short"},
                  {"password": " " * 15}, {"password": PASSWORD * 10}, {"enabled": True}):
        result = api.post(USERS, json={**credentials("other"), "role": "agent", **value})
        assert result.status_code == 422 and PASSWORD not in result.text


def test_local_setup_and_recovery(api, monkeypatch):
    for operation in ("create", "reset"):
        password = PASSWORD + operation
        args = ["accounts", operation, "lead"]
        if operation == "create":
            args += ["--role", "admin"]
        monkeypatch.setattr("sys.argv", args)
        monkeypatch.setattr(accounts, "getpass", lambda prompt: password)
        accounts.main()
        assert api.get(ME).status_code == 401
        assert api.post(LOGIN, json={"username": "lead", "password": password}).json()["role"] == "admin"


def test_temporary_password_restricts_all_roles(api):
    me = sign_in(api).json()
    assert api.patch(f"{USERS}/{me['id']}", json={"password": NEW}).status_code == 409
    created = api.post(USERS, json={**credentials("trial"), "role": "admin"}).json()
    other = TestClient(main.app, headers=HEADER)
    assert other.post(LOGIN, json=credentials("trial")).json()["must_change"]
    assert other.get(ME).json()["permissions"] == []
    for url in (USERS, "/api/cases", "/api/analytics", "/api/history/conversations"):
        assert other.get(url).status_code == 403
    assert other.post(CHANGE, json={"current_password": PASSWORD, "new_password": NEW}).is_success
    assert other.get(ME).status_code == 401
    assert other.post(LOGIN, json=dict(username="trial", password=NEW)).json()["must_change"] is False
    assert other.get(USERS).is_success
    assert api.patch(f"{USERS}/{created['id']}", json={"password": PASSWORD}).is_success
    assert other.post(LOGIN, json=credentials("trial")).json()["must_change"]


def test_change_requires_password_and_revokes_sessions(api):
    sign_in(api, "agent")
    other = TestClient(main.app, headers=HEADER)
    other.post(LOGIN, json=credentials("agent"))
    for current, new, status in [("bad", NEW, 403), (PASSWORD, PASSWORD, 422), (PASSWORD, "short", 422),
                                 (PASSWORD, NEW, 200)]:
        result = api.post(CHANGE, json=dict(current_password=current, new_password=new))
        assert result.status_code == status and PASSWORD not in result.text
    assert other.get(ME).status_code == api.get(ME).status_code == 401
    assert api.post(LOGIN, json=credentials("agent")).status_code == 401
    assert api.post(LOGIN, json=dict(username="agent", password=NEW)).is_success


@pytest.mark.parametrize("path", [ISSUE, RESET])
def test_public_password_recovery_routes_removed(api, path):
    assert api.post(path, json={}).status_code == 404
    sign_in(api)
    assert api.post(path, json={}).status_code == 404


@pytest.mark.parametrize("role", ["agent", "supervisor", "admin"])
def test_panel_access_matrix(api, monkeypatch, role):
    monkeypatch.delenv("SANDBOX_ROLE_PICKER", raising=False)
    assert api.get(PANEL).json() == {"enabled": False}
    assert api.post(PANEL, json={"role": role}).status_code == 403
    monkeypatch.setenv("SANDBOX_ROLE_PICKER", "1")
    assert api.get(PANEL).json() == {"enabled": True}
    profile = api.post(PANEL, json={"role": role}).json()
    assert profile == api.get(ME).json()
    assert profile["panel"] and profile["role"] == role
    assert api.get("/api/cases").is_success
    assert api.get("/api/analytics").status_code == (403 if role == "agent" else 200)
    assert api.get(USERS).status_code == (200 if role == "admin" else 403)
    assert api.post(CHANGE, json=dict(current_password=PASSWORD, new_password=NEW)).status_code == 403
    created = api.post(USERS, json={**credentials("test.agent"), "role": "agent"})
    if role == "admin":
        assert created.status_code == 201
        assert api.patch(f"{USERS}/{created.json()['id']}", json={"enabled": False}).is_success
    else:
        assert created.status_code == 403
    assert api.post(LOGOUT).is_success
    assert api.get(ME).status_code == 401


def test_panel_validates_choice_rotates_and_expires(api, monkeypatch, staff_db):
    monkeypatch.setenv("SANDBOX_ROLE_PICKER", "1")
    sign_in(api)
    first = TestClient(main.app)
    first.cookies.set(auth.COOKIE, api.cookies[auth.COOKIE])
    assert api.post(PANEL, json={"role":"owner"}).status_code == 422
    assert api.post(PANEL, json={"role":"agent", "permissions":["users"]}).status_code == 422
    assert api.post(PANEL, json={"role":"admin"}, headers={"Origin":"https://other.example"}).status_code == 403
    assert api.post(PANEL, json={"role":"admin"}).is_success
    assert first.get(ME).status_code == 401
    admin_id = api.get(USERS).json()[0]["id"]
    assert api.patch(f"{USERS}/{admin_id}", json={"enabled":False}).status_code == 409
    old = TestClient(main.app)
    old.cookies.set(auth.COOKIE, api.cookies[auth.COOKIE])
    assert api.post(PANEL, json={"role":"agent"}).is_success
    assert old.get(ME).status_code == 401
    assert api.get(USERS).status_code == 403
    monkeypatch.setenv("SANDBOX_ROLE_PICKER", "0")
    assert api.get(ME).status_code == 401
    monkeypatch.setenv("SANDBOX_ROLE_PICKER", "1")
    with staff_db.begin() as conn:
        conn.execute(auth.panel_sessions.update().values(expires=0))
    assert api.get(ME).status_code == 401
