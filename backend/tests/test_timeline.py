import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import activity, auth, conversations, db, followup, main, timeline, tms

PATH = "/api/shipments/A1/timeline"
CHAT = "/api/conversations/N1"
WHEN = "2026-12-21T09:00:00+05:30"
LATER = "2026-12-22T09:00:00+05:30"


def case(**values):
    return dict(dict(awb="A1", ndr_id="N1", brand="Demo", reason="CUSTOMER_NOT_REACHABLE",
                     attempt=1, attempted_at=WHEN, payment="COD", language="en"), **values)


@pytest.fixture
def desk(staff_db, staff_client, monkeypatch):
    db.save_snapshot([case()], staff_db)
    monkeypatch.setattr(timeline, "engine", staff_db)
    monkeypatch.setattr(conversations, "engine", staff_db)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    calls = []
    data = {"awb": "A1", "address": "PRIVATE", "timeline": [
        dict(at=LATER, event="REATTEMPT_SCHEDULED", detail="PRIVATE"),
        dict(at=WHEN, event="DELIVERY_FAILED", phone="PRIVATE")]}

    def handle(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(data.get("code", 200), json=data)

    monkeypatch.setattr(tms, "sandbox", lambda: httpx.Client(
        base_url="https://example.test", transport=httpx.MockTransport(handle)))
    return staff_client, staff_db, calls, data


def kinds(response):
    assert response.status_code == 200
    return [e["kind"] for e in response.json()["events"]]


def test_history_requires_staff_and_known_shipment(desk):
    api, _, calls, _ = desk
    anon = TestClient(main.app)
    assert anon.get(PATH).status_code == 401
    assert anon.post(PATH + "/refresh").status_code == 401
    credentials = dict(username="agent", password="test timeline agent password")
    auth.create_user(auth.NewUser(**credentials, role="agent"))
    anon.headers["X-NDR-Request"] = "1"
    assert anon.post("/api/auth/login", json=credentials).is_success
    assert anon.get(PATH).headers["cache-control"] == "no-store"
    unknown = PATH.replace("A1", "A2")
    assert api.get(unknown).status_code == 404
    assert api.post(unknown + "/refresh").status_code == 404
    assert calls == []
    assert anon.post(PATH + "/refresh").is_success
    anon.headers.pop("X-NDR-Request")
    assert anon.post(PATH + "/refresh").status_code == 403
    assert calls == [("GET", "/v1/shipments/A1")]


def test_archive_multiple_attempts_order_dedup_and_privacy(desk):
    api, database, calls, data = desk
    data["timeline"][0]["at"] = "2026-12-21T10:00:00+05:30"
    data["timeline"] += [dict(at=LATER, event="DELIVERY_FAILED"), dict(at=LATER, event="PRIVATE")]
    db.save_snapshot([case(ndr_id="N2", attempt=2, attempted_at=LATER), case(awb="B1", ndr_id="N3")], database)
    db.save_snapshot([], database)
    assert kinds(api.get(PATH)) == ["DELIVERY_FAILED"] * 2 and not calls
    first = api.post(PATH + "/refresh").json()
    second = api.post(PATH + "/refresh")
    assert first["events"] == second.json()["events"] == api.get(PATH).json()["events"]
    assert kinds(second) == ["DELIVERY_FAILED", "REATTEMPT_SCHEDULED", "DELIVERY_FAILED", "OTHER"]
    assert [e["ndr_id"] for e in first["events"]] == ["N1", "N1", "N2", "N2"]
    assert first["reports"] == 2 and first["checked_at"]
    assert "PRIVATE" not in second.text
    with database.connect() as conn:
        assert "PRIVATE" not in str(conn.execute(select(db.checks)).all())
    assert calls == [("GET", "/v1/shipments/A1")] * 2


@pytest.mark.parametrize("change", [{"awb": "wrong"}, {"code": 404}, {"timeline": [{"at": "bad", "event": "X"}]}])
def test_failed_refresh_keeps_cached_history(desk, change):
    api, _, _, data = desk
    previous = api.post(PATH + "/refresh").json()
    data.update(change)
    assert api.post(PATH + "/refresh").status_code == 503
    assert api.get(PATH).json() == previous


def test_reminder_desk_takeover_and_opt_out(desk, monkeypatch):
    api, database, calls, _ = desk
    monkeypatch.setattr(tms, "contact_status", lambda *args: "open")
    monkeypatch.setattr(tms, "sync_action", lambda *args, **kwargs: True)
    opened = api.post(CHAT).json()
    due = opened["followup"]["due_at"]
    followup.run_due(database, lambda: due)
    followup.run_due(database, lambda: due + opened["followup"]["wait_seconds"])
    for rev, action in [(2, "takeover"), (3, "desk_ack")]:
        assert api.post(CHAT + "/desk", json=dict(revision=rev, action=action)).is_success
    assert api.post(CHAT + "/desk", json=dict(revision=3, action="desk_ack")).status_code == 409
    for rev, text in [(4, "PRIVATE"), (5, "STOP")]:
        assert api.post(CHAT + "/messages", json=dict(revision=rev, text=text)).is_success
    response = api.get(PATH)
    # Timer ticks use a simulated future clock, so compare membership independently of wall time.
    assert sorted(kinds(response)) == sorted(["DELIVERY_FAILED", "greeting", "reminder", "escalated",
        "takeover", "desk_ack", "reply", "stop", "opt_out_verified"])
    events = response.json()["events"]
    assert [e["staff"] for e in events if e["source"] == "desk"] == ["desk", "desk"]
    assert all(e["at"] for e in events) and "PRIVATE" not in response.text and not calls


def test_preexisting_messages_have_no_invented_times(desk):
    api, database, _, _ = desk
    state = {"messages": [{"sender": "agent", "text": "PRIVATE"}, {"sender": "customer", "text": "PRIVATE"}],
             "status": "human", "followup": {"opened_at": 1800000000, "taken_at": 1800000010}}
    with database.begin() as conn:
        conn.execute(db.chats.insert().values(awb="A1", ndr_id="N1", revision=3, state=state))
    result = api.get(PATH)
    assert kinds(result) == ["DELIVERY_FAILED", "greeting", "takeover", "reply"]
    assert result.json()["events"][-1]["at"] is None and "PRIVATE" not in result.text


def test_event_and_chat_commit_together(desk, monkeypatch):
    api, _, _, _ = desk
    api.post(CHAT)
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise RuntimeError("storage unavailable")
        patch.setattr(activity, "record", fail)
        with pytest.raises(RuntimeError, match="storage unavailable"):
            api.post(CHAT + "/desk", json=dict(revision=0, action="takeover"))
    assert api.get(CHAT).json()["revision"] == 0
    assert kinds(api.get(PATH)) == ["DELIVERY_FAILED", "greeting"]
