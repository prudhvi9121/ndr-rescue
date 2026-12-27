import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import archive, auth, conversations, db, main, tms

PATH = "/api/history/conversations"


def report(index, **changes):
    return dict({"ndr_id": f"N{index}", "awb": f"A{index}", "attempt": 1, "brand": "Demo",
                 "reason": "CUSTOMER_NOT_REACHABLE", "payment": "COD", "language": "en",
                 "attempted_at": "2026-12-21T09:00:00+05:30"}, **changes)


@pytest.fixture
def history(staff_db, monkeypatch):
    for module in (archive, conversations):
        monkeypatch.setattr(module, "engine", staff_db)
    monkeypatch.setattr(tms, "sandbox", lambda: pytest.fail("Archive must not contact TMS"))
    creds = dict(username="archive.agent", password="temporary archive credentials")
    auth.create_user(auth.NewUser(**creds, role="agent"))
    api = TestClient(main.app, headers={"X-NDR-Request": "1"})
    assert api.post("/api/auth/login", json=creds).is_success
    return api, staff_db


def test_archive_roles_and_missing_report(history):
    api, _ = history
    assert api.get(PATH).json() == {"total": 0, "items": []}
    assert api.get(PATH + "/N1").status_code == 404
    anon = TestClient(main.app)
    for url in (PATH, PATH + "/N1"):
        assert anon.get(url).status_code == 401
        assert api.post(url).status_code == 405
    assert api.get(PATH + "?scope=bad").status_code == 422
    assert api.get(PATH + "?limit=101").status_code == 422


def test_full_import_preserves_separate_attempts_transcript_and_desk_staff(history, monkeypatch):
    api, database = history
    a, b = report(1), report(2, awb="A1", attempt=2, brand="Brand 2")
    db.save_snapshot([a], database)
    assert api.post("/api/conversations/N1").is_success
    assert api.post("/api/conversations/N1/messages", json={"revision": 0, "text": "tomorrow"}).is_success
    db.save_snapshot([b], database)
    assert api.post("/api/conversations/N2").is_success
    assert api.post("/api/conversations/N2/desk", json={"revision": 0, "action": "takeover"}).is_success
    monkeypatch.setattr(tms, "contact_status", lambda *args: "open")
    api.post("/api/conversations/N2/desk", json={"revision": 1, "action": "desk_ack"}).raise_for_status()
    api.post("/api/conversations/N2/desk", json={"revision": 2, "action": "close"}).raise_for_status()
    assert api.get(PATH + "?q=a1").json()["total"] == 2
    assert api.get(PATH + "?q=Brand%202").json()["items"][0]["ndr_id"] == "N2"
    assert api.get(PATH + "?scope=queue").json()["items"][0]["chat_status"] == "closed"
    saved = api.get(PATH + "?scope=archived&q=n1").json()
    assert saved["total"] == 1 and saved["items"][0]["ndr_id"] == "N1"
    assert "messages" not in saved["items"][0]
    before = api.get("/api/conversations/N1").json()
    transcript = api.get(PATH + "/N1")
    assert transcript.headers["cache-control"] == "no-store"
    assert transcript.json()["in_queue"] is False
    assert transcript.json()["messages"][1]["text"] == "tomorrow"
    assert all(m["at"] for m in transcript.json()["messages"])
    assert api.get("/api/conversations/N1").json() == before
    second = api.get(PATH + "/N2").json()
    assert second["attempt"] == 2 and second["messages"][-1]["staff"] == "archive.agent"


def test_old_chats_no_draft_decryption_or_private_fields(history):
    api, database = history
    state = dict(status="confirming", language="ta", encrypted_draft="PRIVATE", action_id="PRIVATE",
                 address={"city": "PRIVATE"}, messages=[{"sender": "agent", "text": "Hello", "key": "PRIVATE"},
                     {"sender": "customer", "text": "PRIVATE 9988776655"}])
    with database.begin() as conn:
        conn.execute(db.chats.insert().values(ndr_id="N1", awb="A1", revision=1, state=state))
    for url in (PATH, PATH + "/N1"):
        result = api.get(url)
        assert result.is_success and "PRIVATE" not in result.text and "9988776655" not in result.text
    assert result.json()["messages"][1]["at"] is None
    assert result.json()["brand"] is None and result.json()["language"] == "ta"
    with database.connect() as conn:
        assert conn.scalar(select(db.chats.c.state)) == state


def test_browse_beyond_latest_fifty_without_duplicate_rows(history):
    api, database = history
    rows = [report(n) for n in range(64)]
    db.save_snapshot(rows, database)
    with database.begin() as conn:
        conn.execute(db.chats.insert(), [dict(ndr_id=r["ndr_id"], awb=r["awb"], revision=0,
            state=dict(status="closed", language="en", messages=[])) for r in rows])
    db.save_snapshot([], database)
    ids = []
    for offset in (0, 20, 40, 60):
        result = api.get(PATH, params=dict(scope="archived", offset=offset)).json()
        assert result["total"] == 64
        ids.extend(r["ndr_id"] for r in result["items"])
    assert len(ids) == len(set(ids)) == 64
    assert api.get(PATH, params={"q": "%"}).json()["total"] == 0
