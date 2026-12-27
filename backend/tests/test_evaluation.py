import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import eval_api, evaluate, tms
from app.eval_api import Evaluation, PREFIX
from app.evaluate import FakeTMS, KEY, MONDAY
from app.replies import COPY


@pytest.fixture
def demo(monkeypatch):
    fake = FakeTMS("A1", "CUSTOMER_NOT_REACHABLE", "en", "Pune")
    other = FakeTMS("A1", "CUSTOMER_REFUSED", "hi", "Pune")
    now = [0]
    monkeypatch.setenv("REMINDER_AFTER_SECONDS", "10")
    monkeypatch.setenv("ESCALATE_AFTER_SECONDS", "20")
    def connect(key):
        if key == KEY:
            return fake.client(key)
        if key == "other-key":
            return other.client(KEY)
        raise ValueError("No default tenant allowed")

    def no_network(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    service = Evaluation(connect, lambda: MONDAY, lambda: now[0], infer=lambda _: None)
    app = FastAPI()
    app.include_router(service.router)
    with TestClient(app) as api:
        yield api, service, fake, other, now


def start(api, key=KEY):
    response = api.post(PREFIX, json={"awb": "A1", "tms_api_key": key})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert key not in response.text
    body = response.json()
    assert set(body) == {"conversation_id", "messages"}
    assert isinstance(body["conversation_id"], str) and body["conversation_id"]
    assert all(set(m) == {"text"} and isinstance(m["text"], str) for m in body["messages"])
    assert body["messages"][0]["text"]
    return body["conversation_id"]


def send(api, cid, text):
    response = api.post(f"{PREFIX}/{cid}/messages", json={"text": text})
    if response.is_success:
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        body = response.json()
        assert set(body) == {"messages"}
        assert isinstance(body["messages"], list)
        assert all(set(m) == {"text"} and isinstance(m["text"], str) and m["text"] for m in body["messages"])
    return response


def test_submission_contract_for_opener_proposal_and_silence(demo):
    api, _, fake, *_ = demo
    cid = start(api)
    assert send(api, cid, "tomorrow evening").json() == {
        "messages": [{"text": evaluate.COPY["confirm"][0].format(day="2026-12-22", slot="evening")}]}
    assert not fake.writes
    send(api, cid, "yes").raise_for_status()
    assert send(api, cid, "yes").json() == {"messages": []}
    assert len(fake.writes) == 1


WORKFLOWS = [
    ("CUSTOMER_NOT_REACHABLE", "tomorrow evening"),
    ("FUTURE_DELIVERY_REQUESTED", "tomorrow evening"),
    ("ADDRESS_ISSUE", "12 Park Road, near City Hall, Pune, 411001"),
    ("COD_NOT_READY", "pay online"),
    ("CUSTOMER_REFUSED", "return to seller"),
]


@pytest.mark.parametrize("reason,proposal", WORKFLOWS)
def test_abuse_ends_each_workflow_without_writing(demo, reason, proposal):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = reason
    cid = start(api)
    send(api, cid, proposal).raise_for_status()
    state = service.sessions[cid].state
    assert state["status"] == "confirming"
    assert send(api, cid, "Go to hell, idiot! Return this parcel").json() == {
        "messages": [{"text": COPY["closed"][0]}]}
    assert state["status"] == "closed" and "address" not in state
    assert not any(state.get(k) for k in ("return_reason", "action_id", "date", "slot"))
    assert "idiot" not in str(state) and "due_at" not in state["followup"]
    assert send(api, cid, "yes").json() == {"messages": []}
    assert not fake.writes


@pytest.mark.parametrize("reason,proposal", WORKFLOWS)
def test_return_replaces_each_proposal_once(demo, reason, proposal):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = reason
    cid = start(api)
    send(api, cid, proposal).raise_for_status()
    assert send(api, cid, "I never ordered this").json() == {
        "messages": [{"text": COPY["return_confirm"][0]}]}
    state = service.sessions[cid].state
    assert state["return_reason"] == "not_ordered" and "address" not in state
    assert not state.get("date") and not state.get("slot") and not fake.writes
    assert send(api, cid, "Confirm return").json() == {"messages": [{"text": COPY["rto"][0]}]}
    assert send(api, cid, "Confirm return").json() == {"messages": []}
    assert [action for _, action, _ in fake.writes] == ["rto"]
    assert fake.report["status"] == "closed" and fake.shipment["next_attempt"] is None


@pytest.mark.parametrize("reason,proposal", WORKFLOWS)
def test_stop_outranks_abuse_and_return(demo, reason, proposal):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = reason
    cid = start(api)
    send(api, cid, proposal).raise_for_status()
    send(api, cid, "STOP, idiot. Return this parcel.").raise_for_status()
    assert service.sessions[cid].state["status"] == "opted_out"
    assert send(api, cid, "yes").json() == {"messages": []}
    assert [action for _, action, _ in fake.writes] == ["opt_out"]


@pytest.mark.parametrize("reason,request_text,language,keep,flow", [
    ("ADDRESS_ISSUE", "Return to seller", "en", "Keep order", "address"),
    ("COD_NOT_READY", "Wapas bhejo", "hinglish", "Dobara delivery", "payment"),
    ("ADDRESS_ISSUE", "वापस भेजें", "hi", "दोबारा डिलीवरी", "address"),
    ("COD_NOT_READY", "திருப்பி அனுப்புங்கள்", "ta", "மீண்டும் டெலிவரி", "payment"),
])
def test_keep_restarts_unfinished_task(demo, reason, request_text, language, keep, flow):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = reason
    cid = start(api)
    send(api, cid, request_text).raise_for_status()
    state = service.sessions[cid].state
    assert state["flow"] == "rto" and state["language"] == language
    send(api, cid, keep).raise_for_status()
    assert state["flow"] == flow and state["status"] == "collecting"
    assert "return_reason" not in state and "refusal_ndr" not in state
    send(api, cid, "Yes").raise_for_status()
    assert not fake.writes


@pytest.mark.parametrize("reason,text", [
    ("COD_NOT_READY", "I don't want to pay online"),
    ("COD_NOT_READY", "Cancel the payment link"),
    ("ADDRESS_ISSUE", "12 Return Road, near bus stop, Pune, 411001"),
    ("ADDRESS_ISSUE", "Don't return it"),
    ("CUSTOMER_NOT_REACHABLE", "Cancel my delivery slot"),
    ("FUTURE_DELIVERY_REQUESTED", "Can I cancel this order?"),
    ("FUTURE_DELIVERY_REQUESTED", "I don't want it today"),
    ("CUSTOMER_REFUSED", "Don't send it back"),
])
def test_declining_option_or_uncertain_reply_never_confirms_return(demo, reason, text):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = reason
    cid = start(api)
    send(api, cid, text).raise_for_status()
    assert service.sessions[cid].state.get("flow") != "rto"
    assert not fake.writes


def test_return_after_address_verification_does_not_book_or_repeat_update(demo):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = "ADDRESS_ISSUE"
    cid = start(api)
    for message in ["12 Park Road, near City Hall, Pune, 411001", "Yes", "tomorrow evening",
                    "cancel this order", "Confirm return"]:
        send(api, cid, message).raise_for_status()
    assert service.sessions[cid].state["status"] == "rto"
    assert [action for _, action, _ in fake.writes] == ["address_update", "rto"]
    assert [event["event"] for event in fake.shipment["timeline"]] == ["ADDRESS_UPDATED", "RTO_CONFIRMED"]


@pytest.mark.parametrize("text", ["I didn't place this order", "I refuse this delivery", "Send this package back",
                                  "Maine order nahi kiya", "मुझे यह पार्सल नहीं चाहिए", "நான் ஆர்டர் செய்யவில்லை"])
def test_direct_refusal_from_cod_requires_confirmation(demo, text):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = "COD_NOT_READY"
    cid = start(api)
    send(api, cid, text).raise_for_status()
    state = service.sessions[cid].state
    assert state["flow"] == "rto" and state["status"] == "confirming" and not fake.writes
    send(api, cid, "Don't return it").raise_for_status()
    assert state["flow"] == "payment" and state["status"] == "collecting" and not fake.writes


@pytest.mark.parametrize("text", ["You idiot", "Pagal ho", "तुम बेवकूफ हो", "முட்டாள்"])
def test_abuse_clears_existing_return_after_payment_declined(demo, text):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = "COD_NOT_READY"
    cid = start(api)
    state = service.sessions[cid].state
    send(api, cid, "I don't want to pay online").raise_for_status()
    assert state["status"] == "kept_cod"
    send(api, cid, "Return to seller").raise_for_status()
    assert state["status"] == "confirming"
    send(api, cid, text).raise_for_status()
    assert state["status"] == "closed" and "return_reason" not in state
    assert state["messages"][-2]["text"] == "Abusive reply hidden"
    assert send(api, cid, "Confirm return").json() == {"messages": []}
    assert not fake.writes


def test_changed_reason_blocks_return_from_payment(demo):
    api, _, fake, *_ = demo
    fake.report["reason_code"] = "COD_NOT_READY"
    cid = start(api)
    send(api, cid, "Cancel my order").raise_for_status()
    fake.report["reason_code"] = "CUSTOMER_REFUSED"
    assert send(api, cid, "Confirm return").status_code == 503
    assert not fake.writes


def test_tenant_isolation_same_awb_and_synchronous_confirmation(demo):
    api, service, fake, other, _ = demo
    first = start(api)
    second = start(api, "other-key")
    assert first != second and start(api) == first
    assert service.sessions[second].state["language"] == "hi"
    proposal = send(api, first, "tomorrow evening").json()
    assert len(proposal["messages"]) == 1 and "2026-12-22" in proposal["messages"][0]["text"]
    assert not fake.writes
    assert "scheduled" in send(api, first, "yes").json()["messages"][0]["text"]
    assert fake.shipment["next_attempt"]["slot"] == "evening"
    assert send(api, first, "yes").json()["messages"] == []
    assert len(fake.writes) == 1 and not other.writes


@pytest.mark.parametrize("body", [
    {"awb": "A1"}, {"awb": "A1", "tms_api_key": ""},
    {"awb": "A1", "tms_api_key": "SECRET\nvalue"},
    {"awb": "../path", "tms_api_key": "SECRET"}, {"tms_api_key": "SECRET"},
    {"awb": "A1", "tms_api_key": "SECRET", "extra": "SECRET"},
])
def test_validation_never_echoes_secret(demo, body):
    api, service, *_ = demo
    response = api.post(PREFIX, json=body)
    assert response.status_code == 422 and "SECRET" not in response.text and not service.sessions


def test_unknown_expired_and_invalid_messages(demo):
    api, service, _, _, now = demo
    cid = start(api)
    assert send(api, "missing", "hello").status_code == 404
    assert send(api, cid, "  ").status_code == 422
    now[0] = eval_api.TTL + 1
    service.tick_at(now[0])
    assert send(api, cid, "hello").status_code == 404 and not service.sessions


@pytest.mark.parametrize("change", [{"status": "closed"}, {"awb": "other"}])
def test_must_match_live_open_report(demo, change):
    api, service, fake, *_ = demo
    fake.report.update(change)
    response = api.post(PREFIX, json={"awb": "A1", "tms_api_key": KEY})
    assert response.status_code == 409 and not service.sessions


def test_stop_acknowledged_once_then_silent(demo):
    api, service, fake, _, _ = demo
    cid = start(api)
    assert "opted out" in send(api, cid, "STOP").json()["messages"][0]["text"]
    assert send(api, cid, "STOP").json()["messages"] == []
    assert send(api, cid, "tomorrow morning").json()["messages"] == []
    service.tick_at(300)
    assert len(fake.writes) == 1 and fake.writes[0][1] == "opt_out"
    assert "due_at" not in service.sessions[cid].state["followup"]


def test_timer_one_reminder_then_escalate(demo):
    api, service, fake, _, now = demo
    cid = start(api)
    state = service.sessions[cid].state
    for instant in (9, 10, 11, 30, 31):
        now[0] = instant
        service.tick_at(instant)
    assert len(state["messages"]) == 2 and state["status"] == "escalated"
    assert not send(api, cid, "tomorrow evening").json()["messages"] and not fake.writes


def test_customer_reply_cancels_reminder(demo):
    api, service, fake, _, _ = demo
    cid = start(api)
    send(api, cid, "What is the cricket score today?")
    service.tick_at(100)
    state = service.sessions[cid].state
    assert not state["date"] and not state["slot"] and "due_at" not in state["followup"]
    assert not fake.writes


def test_lost_write_readback_reconciles_without_second_post(demo, monkeypatch):
    api, _, fake, *_ = demo
    cid = start(api)
    send(api, cid, "tomorrow morning")
    original = fake.handle
    def unavailable(req):
        if fake.writes:
            raise httpx.ReadTimeout("Simulated read timeout")
        return original(req)
    with monkeypatch.context() as patch:
        patch.setattr(fake, "handle", unavailable)
        assert send(api, cid, "yes").status_code == 503
    assert "scheduled" in send(api, cid, "yes").json()["messages"][0]["text"]
    assert len(fake.writes) == 1


def test_address_rejection_and_verification(demo):
    api, service, fake, *_ = demo
    fake.report["reason_code"] = "ADDRESS_ISSUE"
    cid = start(api)
    reply = send(api, cid, "Flat 4 Test Road, Near Clock Tower, 4110")
    assert "six-digit" in reply.text and not fake.pins
    assert send(api, cid, "411001").status_code == 200 and not fake.writes
    reply = send(api, cid, "yes")
    assert len(reply.json()["messages"]) == 2
    assert fake.writes[0][2]["city"] == "Pune" and fake.pins == ["411001", "411001"]
    assert "address" not in service.sessions[cid].state and "Clock Tower" not in reply.text


def test_evaluation_rate_limits_distinct_keys(monkeypatch):
    monkeypatch.setenv("TMS_API_KEY", "operations")
    buckets = []
    monkeypatch.setattr(tms, "wait_for_request", lambda bucket=1: buckets.append(bucket))
    for key in ("operations", KEY, KEY, "other-key"):
        with tms.sandbox(key) as client:
            getattr(client, "pace_request", tms.wait_for_request)()
    assert buckets[0] == 1 and buckets[1] == buckets[2] and len(set(buckets)) == 3


def test_gold_does_not_change_routing_and_malformed_rows_are_counted(tmp_path):
    row = dict(conversation_id="CONV1", language="en", reason_code="CUSTOMER_NOT_REACHABLE",
               customer_turns=["tomorrow evening", "yes"], city="Pune",
               gold={"action": "reattempt", "day_offset": 1, "slot": "evening"})
    path = tmp_path / "pilot.jsonl"
    path.write_text(json.dumps(row), encoding="utf-8")
    assert evaluate.run(path, 1)["ok"] and not evaluate.run(path)["ok"]
    wrong = dict(row, conversation_id="CONV2", gold={"action": "rto"})
    path.write_text("\n".join([json.dumps(row), json.dumps(wrong), json.dumps(row), "PRIVATE"]), encoding="utf-8")
    result = evaluate.run(path, 4)
    assert not result["ok"] and result["failed"] == 3 and result["cases"][1]["actual"] == "reattempt"
    assert "PRIVATE" not in str(result)
