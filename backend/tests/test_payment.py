import json

import httpx
import pytest
from sqlalchemy import create_engine

from app import conversations, payment, tms
from app.db import get_snapshot, save_snapshot

PATH = "/api/conversations/C1"


@pytest.mark.parametrize("language,request_text,yes,keep", [
    ("en", "Can I pay online?", "Yes, correct", "Keep COD"),
    ("hinglish", "UPI link bhej do", "Haan sahi hai", "COD hi rakho"),
    ("hi", "क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "हाँ, सही है", "नकद रखना है"),
    ("ta", "ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி", "பணம் தருகிறேன்"),
])
def test_consent_and_refusal(language, request_text, yes, keep):
    chat = payment.opening(language, "349")
    assert "₹349" in chat["messages"][0]["text"]
    payment.turn(chat, request_text)
    assert chat["status"] == "confirming" and "action_id" not in chat
    payment.turn(chat, keep)
    assert chat["status"] == "kept_cod" and "action_id" not in chat
    payment.turn(chat, request_text)
    payment.turn(chat, yes)
    assert chat["status"] == "pending" and chat["action_id"]
    assert chat["language"] == language


@pytest.mark.parametrize("text", ["Yes?", "Yes, but give a discount", "Please refund",
                                  "No thanks", "I don't want to pay online", "OTP 734529",
                                  "user@upi", "I already paid", "Please send me a link"])
def test_ambiguous_or_sensitive_reply_cannot_switch(text):
    chat = payment.opening("en", "349")
    payment.turn(chat, "Yes")
    assert chat["status"] == "confirming" and "action_id" not in chat
    payment.turn(chat, text)
    assert "action_id" not in chat and "734529" not in str(chat) and "user@upi" not in str(chat)


@pytest.mark.parametrize("amount", [0, None, -1, "NaN", "30.001", True])
def test_bad_offer(amount):
    assert tms.cod_amount(dict(status="NDR", opted_out=False, payment_mode="COD", cod_amount=amount)) is None


@pytest.fixture
def demo(tmp_path, monkeypatch, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'cod.sqlite'}")
    save_snapshot([dict(ndr_id="C1", awb="A1", brand="Demo", reason="COD_NOT_READY", attempt=1,
                        attempted_at="2026-12-25", payment="COD", language="en")], db)
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    shipment = dict(awb="A1", status="NDR", payment_mode="COD", cod_amount=349, opted_out=False)
    writes = []

    def handle(req):
        if req.method == "GET":
            assert req.url.path == "/v1/shipments/A1"
            return httpx.Response(200, json=shipment)
        writes.append(req.headers["Idempotency-Key"])
        if req.url.path == "/v1/shipments/A1/opt-out":
            shipment["opted_out"] = True
            return httpx.Response(200, json={})
        assert req.url.path == "/v1/shipments/A1/payment-mode"
        assert json.loads(req.content) == {"mode": "prepaid"}
        if shipment.get("simulate_link"):
            shipment.update(payment_mode="PREPAID_PENDING", payment_link="https://example.test/private-token",
                            timeline=[{"event": "PAYMENT_LINK_SENT"}])
        elif not shipment.get("stale_read"):
            shipment.update(payment_mode="PREPAID", cod_amount=0)
        if shipment.get("lost"):
            raise httpx.ReadTimeout("Response lost")
        return httpx.Response(200, json={"payment_link": "https://example.test/private-token"})

    monkeypatch.setattr(tms, "sandbox", lambda: httpx.Client(
        base_url="https://example.test", transport=httpx.MockTransport(handle)))
    yield staff_client, shipment, writes, db
    db.dispose()


def send(api, text, revision):
    return api.post(PATH + "/messages", json=dict(text=text, revision=revision))


def test_confirm_once(demo):
    api, _, writes, db = demo
    assert api.post(PATH).json()["amount"] == "349"
    assert send(api, "Pay online", 0).json()["status"] == "confirming"
    assert send(api, "Yes", 0).status_code == 409 and not writes
    done = send(api, "Yes", 1).json()
    assert done["status"] == "prepaid" and done["link_generated"]
    assert "private-token" not in str(conversations.load("C1").state)
    assert "private-token" not in str(done) and "action_id" not in done
    assert api.post(PATH).json() == done
    assert get_snapshot(db)["cases"][0]["chat_status"] == "prepaid"
    assert send(api, "Yes", 1).status_code == 409
    assert api.post(PATH + "/retry", json={"revision": 3}).status_code == 409
    assert len(writes) == 1


def test_lost_response_reconciles_without_new_post(demo):
    api, shipment, writes, _ = demo
    api.post(PATH)
    send(api, "UPI", 0)
    shipment["lost"] = True
    assert send(api, "Yes", 1).json()["status"] == "pending"
    assert len(writes) == 3 and len(set(writes)) == 1
    assert api.post(PATH + "/retry", json={"revision": 2}).json()["status"] == "prepaid"
    assert len(writes) == 3


def test_success_requires_readback(demo):
    api, shipment, writes, _ = demo
    api.post(PATH)
    send(api, "Pay online", 0)
    shipment["stale_read"] = True
    assert send(api, "yes", 1).json()["status"] == "pending"
    assert len(writes) == 1


def test_sandbox_link_is_pending_payment_and_never_exposed(demo):
    api, shipment, writes, db = demo
    shipment["simulate_link"] = True
    api.post(PATH)
    send(api, "Pay online", 0)
    done = send(api, "Yes", 1).json()
    assert done["status"] == "prepaid_pending" and done["link_sent"] and done["link_generated"]
    assert "still pending" in done["messages"][-1]["text"]
    assert "private-token" not in str(done) and "private-token" not in str(conversations.load("C1").state)
    assert get_snapshot(db)["cases"][0]["chat_status"] == "prepaid_pending"
    assert api.post(PATH + "/retry", json={"revision": 3}).status_code == 409
    assert len(writes) == 1


@pytest.mark.parametrize("sent", [True, False])
def test_reconcile_pending_mode_without_reissuing_link(demo, sent):
    api, shipment, writes, _ = demo
    api.post(PATH)
    send(api, "Pay online", 0)
    shipment["stale_read"] = True
    assert send(api, "Yes", 1).json()["status"] == "pending"
    shipment.update(payment_mode="PREPAID_PENDING", timeline=[{"event": "PAYMENT_LINK_SENT"}] if sent else [])
    done = api.post(PATH + "/retry", json={"revision": 2}).json()
    assert done["status"] == "prepaid_pending" and done["link_sent"] is sent
    assert len(writes) == 1


def test_amount_changed(demo):
    api, shipment, writes, _ = demo
    api.post(PATH)
    send(api, "Pay online", 0)
    shipment["cod_amount"] = 399
    assert send(api, "yes", 1).json()["status"] == "review"
    assert not writes


def test_status_check_only_reads_and_reconciles_review(demo):
    api, shipment, writes, _ = demo
    api.post(PATH)
    assert api.post(PATH + "/payment-status", json={"revision": 0}).status_code == 409
    send(api, "Pay online", 0)
    shipment["cod_amount"] = 399
    assert send(api, "yes", 1).json()["status"] == "review"
    assert api.post(PATH + "/payment-status", json={"revision": 3}).status_code == 503
    shipment["payment_mode"] = "PREPAID_PENDING"
    assert api.post(PATH + "/payment-status", json={"revision": 3}).status_code == 503
    shipment.update(cod_amount=349, payment_mode="PREPAID_PENDING", timeline=[{"event": "PAYMENT_LINK_SENT"}])
    result = api.post(PATH + "/payment-status", json={"revision": 3}).json()
    assert result["status"] == "prepaid_pending" and "issue" not in result
    assert api.post(PATH + "/payment-status", json={"revision": 4}).json() == result
    shipment["payment_mode"] = "PREPAID"
    assert api.post(PATH + "/payment-status", json={"revision": 4}).json()["status"] == "prepaid"
    assert not writes


@pytest.mark.parametrize("change", [{"status": "CLOSED"}, {"payment_mode": "PREPAID"},
                                     {"opted_out": True}, {"cod_amount": 0}])
def test_ineligible_case(demo, change):
    api, shipment, writes, _ = demo
    shipment.update(change)
    assert api.post(PATH).status_code == 409 and not writes


def test_stop_overrides_confirmation(demo):
    api, shipment, writes, _ = demo
    api.post(PATH)
    send(api, "Pay online", 0)
    stopped = send(api, "STOP", 0).json()
    assert stopped["status"] == "opted_out" and stopped["synced"]
    assert shipment["payment_mode"] == "COD" and len(writes) == 1
