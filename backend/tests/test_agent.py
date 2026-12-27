from datetime import date

import httpx
import pytest
from sqlalchemy import create_engine

from app import conversations, tms
from app.agent import Preference, choices, opening, turn
from app.db import get_snapshot, save_snapshot

MONDAY = date(2026, 12, 21)


@pytest.mark.parametrize("request_text,yes,language,day,slot", [
    ("Please come the day after tomorrow morning", "Yes, correct", "en", "2026-12-23", "morning"),
    ("Kal shaam ko aana", "Haan sahi hai", "hinglish", "2026-12-22", "evening"),
    ("कल दोपहर में आ जाइए।", "हाँ, सही है", "hi", "2026-12-22", "afternoon"),
    ("நாளை மறுநாள் மாலை வாருங்கள்.", "ஆம், சரி", "ta", "2026-12-23", "evening"),
])
def test_languages(request_text, yes, language, day, slot):
    state = opening(None)
    turn(state, request_text, MONDAY)
    assert (state["language"], state["date"], state["slot"]) == (language, day, slot)
    assert state["status"] == "confirming" and day in state["messages"][-1]["text"]
    assert "action_id" not in state
    turn(state, yes, MONDAY)
    assert state["status"] == "pending" and state["action_id"]


def test_partial_replies_and_corrections():
    state = opening("en")
    turn(state, "yes", MONDAY)
    assert "action_id" not in state
    turn(state, "tomorrow", MONDAY)
    assert state["status"] == "collecting"
    turn(state, "morning", MONDAY)
    assert state["status"] == "confirming"
    turn(state, "yes but evening instead", MONDAY)
    assert state["status"] == "confirming" and state["slot"] == "evening"
    turn(state, "no", MONDAY)
    turn(state, "yes", MONDAY)
    assert state["status"] == "collecting" and "action_id" not in state


@pytest.mark.parametrize("text", ["sunday morning", "2026-12-25 evening", "2026-12-20 afternoon",
                                  "tomorrow or today", "kal subah ya shaam", "not tomorrow evening",
                                  "tomorrow evening for a discount", "tomorrow morning at 10"])
def test_invalid_or_unclear(text):
    state = opening("en")
    turn(state, text, MONDAY)
    turn(state, "yes", MONDAY)
    assert state["status"] == "collecting" and "action_id" not in state


def test_sunday_and_midnight():
    saturday = date(2026, 12, 19)
    assert choices(saturday) == ["2026-12-19", "2026-12-21", "2026-12-22"]
    state = opening("en")
    turn(state, "tomorrow afternoon", saturday)
    assert state["date"] is None and state["status"] == "collecting"
    turn(state, "today", saturday)
    assert state["status"] == "confirming"
    turn(state, "yes", MONDAY)
    assert state["status"] == "collecting"


def test_model_can_only_suggest_a_slot():
    state = opening("en")
    prompts = []

    def model(words):
        prompts.append(words)
        return Preference(slot="evening")

    turn(state, "Please come the next day after work Sample Orchard Road", MONDAY, model)
    assert prompts == ["please come the next day after work"]
    assert "orchard" not in str(state).lower()
    assert state["date"] == "2026-12-22" and state["slot"] == "evening"
    assert state["status"] == "confirming" and state["source"] == "model"
    turn(state, "tomorrow after lunch", MONDAY, lambda words: None)
    assert state["status"] == "collecting"
    turn(state, "call 9876543210 after work", MONDAY, model)
    assert "9876543210" not in str(state) and len(prompts) == 1


@pytest.fixture
def api(monkeypatch, tmp_path, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    case = dict(ndr_id="N1", awb="A1", brand="Demo", reason="CUSTOMER_NOT_REACHABLE",
                attempt=1, attempted_at="2026-12-21T05:00:00Z", payment="COD", language="en")
    save_snapshot([case, dict(case, ndr_id="N2", reason="UNKNOWN")], db)
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setattr(conversations, "today_ist", lambda: MONDAY)
    calls = []

    def fake_sync(awb, state, *, on_verified):
        saved = conversations.load("N1").state
        assert saved["action_id"] == state["action_id"]
        calls.append((awb, state["action_id"]))
        return len(calls) > 1

    monkeypatch.setattr(tms, "sync_action", fake_sync)
    client = staff_client
    client.base_url = "http://testserver/api/conversations/"
    yield client, calls, db
    db.dispose()


def test_api_confirmation_persistence_and_retry(api):
    client, calls, db = api
    assert client.post("N2").status_code == 409
    assert client.post("N3").status_code == 404
    assert client.post("N1").json()["revision"] == 0
    assert client.post("N1/messages", json={"text": " ", "revision": 0}).status_code == 422
    client.post("N1/messages", json={"text": "Kal shaam", "revision": 0})
    client.post("N1/messages", json={"text": "parso subah", "revision": 1})
    assert client.post("N1/messages", json={"text": "haan", "revision": 1}).status_code == 409
    assert not calls and client.post("N1").json()["date"] == "2026-12-23"
    pending = client.post("N1/messages", json={"text": "haan", "revision": 2}).json()
    assert "action_id" not in pending and pending["status"] == "pending"
    assert pending["messages"][-1]["sender"] == "customer"
    assert client.post("N1/messages", json={"text": "haan", "revision": 2}).status_code == 409
    done = client.post("N1/retry", json={"revision": 3}).json()
    assert len(calls) == 2 and calls[0] == calls[1]
    assert done["status"] == "scheduled" and done["messages"][-1]["sender"] == "agent"
    assert [case["ndr_id"] for case in get_snapshot(db)["cases"]] == ["N2"]
    assert client.get("").json()["N1"] == "scheduled"
    save_snapshot([], db)
    assert client.post("N1").json() == done


def test_opt_out_silent_even_when_tms_unavailable(api):
    client, calls, _ = api
    client.post("N1")
    stopped = client.post("N1/messages", json={"text": "STOP", "revision": 0}).json()
    assert stopped["status"] == "opted_out" and not stopped["synced"]
    assert len(stopped["messages"]) == 2 and stopped["messages"][-1]["sender"] == "customer"
    assert client.post("N1/messages", json={"text": "tomorrow", "revision": 1}).json() == stopped
    assert client.post("N1/retry", json={"revision": 1}).json()["synced"]
    assert calls[0] == calls[1]


def test_stale_stop_suppresses_other_attempts(api):
    client, calls, db = api
    client.post("N1")
    client.post("N1/messages", json={"text": "tomorrow evening", "revision": 0})
    case = dict(ndr_id="N3", awb="A1", brand="Demo", reason="CUSTOMER_NOT_REACHABLE",
                attempt=2, attempted_at="2026-12-22T05:00:00Z", payment="COD", language="hi")
    save_snapshot([case, dict(case, ndr_id="N4")], db)
    client.post("N3")
    stopped = client.post("N1/messages", json={"text": "STOP", "revision": 0}).json()
    assert stopped["status"] == "opted_out"
    assert client.post("N4").status_code == 409
    assert client.post("N3/messages", json={"text": "kal shaam", "revision": 0}).status_code == 409
    assert len(calls) == 1


def test_tms_opt_out_read_back(monkeypatch):
    state = opening("en")
    turn(state, "STOP", MONDAY)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    requests = []

    def handler(req):
        requests.append(req.method)
        if req.method == "POST":
            assert req.url.path == "/v1/shipments/A1/opt-out"
            assert req.headers["Idempotency-Key"] == state["action_id"]
            assert req.content == b"{}"
        return httpx.Response(200, json={"awb": "A1", "opted_out": "POST" in requests})

    with httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)) as client:
        assert tms.apply_action(client, "A1", state)
    assert requests == ["GET", "POST", "GET"]


@pytest.mark.parametrize("matches", [True, False])
def test_tms_lost_response_and_read_back(monkeypatch, matches):
    state = opening("en")
    turn(state, "tomorrow evening", MONDAY)
    turn(state, "confirm", MONDAY)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    monkeypatch.setattr(tms, "today_ist", lambda: MONDAY)
    keys = []

    def handler(req):
        if req.method == "POST":
            assert req.url.path == "/v1/shipments/A1/reattempt"
            keys.append(req.headers["Idempotency-Key"])
            if len(keys) == 1:
                raise httpx.ReadTimeout("Lost response")
            return httpx.Response(200, json={})
        if not keys:
            return httpx.Response(200, json={"awb": "A1", "status": "NDR"})
        return httpx.Response(200, json={"awb": "A1", "next_attempt": {
            "date": "2026-12-22", "slot": "evening" if matches else "morning"}})

    with httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)) as client:
        assert tms.apply_action(client, "A1", state) is matches
    assert keys == [state["action_id"]] * 2
