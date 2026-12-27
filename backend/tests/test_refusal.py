import json
from datetime import date

import httpx
import pytest
from sqlalchemy import create_engine

from app import conversations, refusal, tms
from app.db import get_snapshot, save_snapshot

DAY = date(2026, 12, 25)
PATH = "/api/conversations/N1"


@pytest.mark.parametrize("lang,request_text,yes,reason", [
    ("en", "I never ordered this. Cancel it.", "Yes, correct", "not_ordered"),
    ("hinglish", "Nahi chahiye ab, wapas le jao", "Haan sahi hai", "declined"),
    ("hi", "मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", "हाँ, सही है", "not_ordered"),
    ("ta", "இனி வேண்டாம், திருப்பி அனுப்புங்கள்.", "ஆம், சரி", "declined"),
])
def test_separate_confirmation(lang, request_text, yes, reason):
    state = refusal.opening(None, "N1")
    refusal.turn(state, request_text, DAY)
    assert state["language"] == lang and state["return_reason"] == reason
    assert state["status"] == "confirming" and "action_id" not in state
    refusal.turn(state, yes, DAY)
    assert state["status"] == "pending" and state["flow"] == "rto" and state["action_id"]


@pytest.mark.parametrize("first,second", [
    ("Return to seller", "Confirm return"), ("Cancel it", "Yes, return it."),
    ("Wapas bhejo", "Haan wapas bhejo"),
    ("वापस भेजें", "वापसी की पुष्टि करें"), ("திருப்பி அனுப்புங்கள்", "திருப்பி அனுப்ப உறுதி"),
])
def test_return_buttons(first, second):
    state = refusal.opening("en", "N1")
    refusal.turn(state, first, DAY)
    assert state["status"] == "confirming"
    refusal.turn(state, second, DAY)
    assert state["status"] == "pending" and state["flow"] == "rto"


@pytest.mark.parametrize("text", ["No", "yes?", "Maybe cancel it", "yes but give a discount", "Wait",
                                  "Don't return it", "I can't take it today", "Not today", "Keep order",
                                  "I want it", "Can I cancel?", "Please refund ₹200", "Not now",
                                  "I don't want to cancel", "Cancel the return", "Don't send it back"])
def test_changed_mind_or_ambiguous_clears_return(text):
    state = refusal.opening("en", "N1")
    refusal.turn(state, "Cancel it", DAY)
    refusal.turn(state, text, DAY)
    assert "return_reason" not in state and state["flow"] != "rto" and "action_id" not in state
    refusal.turn(state, "yes", DAY)
    assert "action_id" not in state


@pytest.fixture
def demo(monkeypatch, tmp_path, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'refusal.sqlite'}")
    save_snapshot([dict(ndr_id="N1", awb="A1", brand="Demo", reason="CUSTOMER_REFUSED",
                        attempt=1, attempted_at="2026-12-25", payment="COD", language="en")], db)
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setattr(conversations, "today_ist", lambda: DAY)
    monkeypatch.setattr(tms, "today_ist", lambda: DAY)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    shipment = dict(awb="A1", status="NDR", opted_out=False, next_attempt=None)
    report = dict(awb="A1", ndr_id="N1", status="open", reason_code="CUSTOMER_REFUSED")
    writes = []

    def handle(req):
        if req.url.path == "/v1/ndr":
            assert req.url.params["awb"] == "A1"
            return httpx.Response(200, json={"data": [report]})
        if req.method == "GET":
            assert req.url.path == "/v1/shipments/A1"
            return httpx.Response(200, json=shipment)
        action = req.url.path.split("/")[-1]
        writes.append((action, req.headers["Idempotency-Key"]))
        body = json.loads(req.content)
        if action == "rto":
            assert body["reason"] in refusal.REASONS.values()
            if not shipment.get("stale"):
                shipment.update(status="RTO_CONFIRMED", timeline=[{"event": "RTO_CONFIRMED"}])
                report["status"] = "closed"
            if shipment.get("lost"):
                raise httpx.ReadTimeout("Reply lost")
        elif action == "reattempt":
            shipment.update(status="REATTEMPT_SCHEDULED", next_attempt=body)
        elif action == "opt-out":
            shipment.update(opted_out=True)
        else:
            pytest.fail(action)
        return httpx.Response(200, json={})

    def sandbox():
        return httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handle))

    monkeypatch.setattr(tms, "sandbox", sandbox)
    api = staff_client
    assert api.post(PATH).json()["flow"] == "refusal"
    yield api, shipment, report, writes, db
    db.dispose()


def send(api, revision, text):
    return api.post(PATH + "/messages", json={"revision": revision, "text": text})


def test_return_once_and_persist(demo):
    api, _, _, writes, db = demo
    assert send(api, 0, "Yes").json()["status"] == "collecting"
    assert send(api, 1, "I never ordered this").json()["status"] == "confirming"
    assert not writes and api.post(PATH).json()["flow"] == "rto"
    done = send(api, 2, "Confirm return").json()
    assert done["status"] == "rto" and "action_id" not in done
    assert get_snapshot(db)["cases"] == []
    assert api.get("/api/conversations").json()["N1"] == "rto"
    assert api.post(PATH).json() == done
    assert send(api, 2, "yes").status_code == 409
    assert send(api, 4, "yes").status_code == 409
    assert api.post(PATH + "/retry", json={"revision": 4}).status_code == 409
    assert len(writes) == 1 and writes[0][0] == "rto"


def test_change_to_delivery_and_stale_reply(demo):
    api, _, _, writes, _ = demo
    send(api, 0, "Return to seller")
    assert send(api, 1, "I can't take it today").json()["date"] is None
    assert send(api, 1, "Confirm return").status_code == 409
    proposal = send(api, 2, "kal shaam").json()
    assert proposal["flow"] == "reattempt" and proposal["date"] == "2026-12-26"
    assert not writes and send(api, 3, "haan").json()["status"] == "scheduled"
    assert [action for action, _ in writes] == ["reattempt"]


def test_change_from_delivery_and_stop(demo):
    api, _, _, writes, _ = demo
    send(api, 0, "tomorrow evening")
    proposal = send(api, 1, "Return to seller").json()
    assert proposal["flow"] == "rto" and proposal["date"] is None
    assert send(api, 1, "yes").status_code == 409
    stopped = send(api, 0, "STOP").json()
    assert stopped["synced"] and stopped["messages"][-1]["sender"] == "customer"
    assert [action for action, _ in writes] == ["opt-out"]


@pytest.mark.parametrize("change", [{"status": "closed"}, {"ndr_id": "N2"},
                                     {"reason_code": "ADDRESS_ISSUE"}, {"awb": "A2"}])
def test_only_matching_open_report_can_be_returned(demo, change):
    api, _, report, writes, _ = demo
    send(api, 0, "Cancel it")
    report.update(change)
    assert send(api, 1, "yes").json()["status"] == "review" and not writes


def test_no_interference_with_existing_booking(demo):
    api, shipment, _, writes, _ = demo
    send(api, 0, "Cancel it")
    shipment["next_attempt"] = {"date": "2026-12-26", "slot": "morning"}
    assert send(api, 1, "yes").json()["status"] == "review" and not writes


def test_readback_required(demo):
    api, shipment, _, writes, _ = demo
    shipment["stale"] = True
    send(api, 0, "Cancel it")
    pending = send(api, 1, "yes").json()
    assert pending["status"] == "pending" and pending["messages"][-1]["sender"] == "customer"
    assert len(writes) == 1


def test_timeout_reuses_key_and_retry_reconciles(demo):
    api, shipment, _, writes, _ = demo
    shipment["lost"] = True
    send(api, 0, "Cancel it")
    assert send(api, 1, "yes").json()["status"] == "pending"
    assert len(writes) == 3 and len(set(writes)) == 1
    assert api.post(PATH + "/retry", json={"revision": 2}).json()["status"] == "rto"
    assert len(writes) == 3


def test_delayed_return_event_is_reconciled_without_reposting(demo):
    api, shipment, _, writes, _ = demo
    shipment["stale"] = True
    send(api, 0, "Cancel it")
    assert send(api, 1, "yes").json()["status"] == "pending"
    shipment.update(status="RTO_CONFIRMED", timeline=[{"event": "DELIVERY_FAILED"}])
    assert api.post(PATH + "/retry", json={"revision": 2}).json()["status"] == "pending"
    shipment["timeline"].append({"event": "RTO_CONFIRMED"})
    assert api.post(PATH + "/retry", json={"revision": 2}).json()["status"] == "rto"
    assert len(writes) == 1
