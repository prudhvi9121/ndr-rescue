import json

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select

from app import address, conversations, tms
from app.db import chats, save_snapshot

FIELDS = dict(line1="Flat 302, Example Apartments", landmark="Central Library", city="Bengaluru", pincode="560038")


@pytest.mark.parametrize("field,value", [("line1", "Example Apartments"), ("line1", "Flat 302"),
                                         ("city", ""), ("landmark", ""), ("pincode", "56003"),
                                         ("pincode", "060038"), ("pincode", "ABCDEF")])
def test_required_fields_before_network(field, value):
    state = address.opening("en", None)
    address.turn(state, "", lambda _: pytest.fail("No network expected"), {**FIELDS, field: value})
    assert state["issue"] == field and state["status"] == "collecting"
    address.turn(state, "yes", lambda _: None)
    assert "action_id" not in state


@pytest.mark.parametrize("text,language,yes", [
    ("Flat 302, Example Apartments, near Central Library, 560038", "en", "Yes, correct"),
    ("Address galat hai. Flat 302, Example Apartments, Central Library ke paas, pincode 560038", "hinglish", "Haan"),
    ("पता गलत है। Flat 302, Example Apartments, Central Library के पास, पिनकोड 560038", "hi", "हाँ, सही है"),
    ("முகவரி தவறு. Flat 302, Example Apartments, Central Library அருகில், பின்கோடு 560038", "ta", "ஆம், சரி"),
])
def test_conversational_address(text, language, yes):
    state = address.opening("en", "Bengaluru")
    address.turn(state, text, lambda _: None)
    assert state["status"] == "confirming" and state["language"] == language
    assert state["address"] == FIELDS and "Library" not in str(state["messages"])
    address.turn(state, yes, lambda _: None)
    assert state["status"] == "pending"


def test_followup_and_stop():
    state = address.opening("en", "Bengaluru")
    address.turn(state, "Flat 302, Example Apartments", lambda _: None)
    assert state["issue"] == "landmark"
    address.turn(state, "Near bus stop, 560038", lambda _: None)
    assert state["status"] == "confirming"
    address.turn(state, "STOP", lambda _: pytest.fail())
    assert state["status"] == "opted_out" and "address" not in state
    assert state["messages"][-1]["sender"] == "customer"


def test_offline_blocks_confirmation_and_rechecks_edits():
    state = address.opening("en", "Bengaluru")
    address.turn(state, "", lambda _: "unavailable", FIELDS)
    assert state["issue"] == "unavailable" and state["status"] == "collecting"
    address.turn(state, "560038", lambda _: None)
    assert state["status"] == "confirming"
    address.turn(state, "999999", lambda _: "unserved")
    assert state["status"] == "collecting" and state["issue"] == "unserved"
    address.turn(state, "Yes", lambda _: None)
    assert "action_id" not in state


@pytest.mark.parametrize("payload,expected", [
    ({"valid": True, "serviceable": True, "pincode": "560038"}, None),
    ({"valid": True, "serviceable": False, "pincode": "560038"}, "unserved"),
    ({"valid": False, "serviceable": True, "pincode": "560038"}, "pincode"),
    ({"valid": True, "serviceable": "false", "pincode": "560038"}, "unavailable"),
    ({"valid": True, "serviceable": True, "pincode": "111111"}, "unavailable"),
    ({}, "unavailable"),
])
def test_pin_response(monkeypatch, payload, expected):
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    with httpx.Client(base_url="https://example.test", transport=transport) as client:
        assert tms.check_pin(client, "560038") == expected


def test_address_api_rejects_stale_confirmation_and_scrubs_draft(tmp_path, monkeypatch, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    save_snapshot([dict(ndr_id="N1", awb="A1", brand="Test", reason="ADDRESS_ISSUE",
                        attempt=1, attempted_at="2026-12-25", payment="COD", language="en")], db)
    monkeypatch.setenv("ADDRESS_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setattr(tms, "address_city", lambda _: "Bengaluru")
    monkeypatch.setattr(tms, "coverage", lambda pin: "unserved" if pin == "999999" else None)
    calls = []

    def sync(awb, state, *, on_verified):
        assert state["address"] == FIELDS
        calls.append(state["action_id"])
        return len(calls) == 2

    monkeypatch.setattr(tms, "sync_action", sync)
    api = staff_client
    path = "/api/conversations/N1"
    assert api.post(path).headers["cache-control"] == "no-store"
    bad = api.post(path + "/address", json={**FIELDS, "revision": 0, "pincode": "999999"}).json()
    assert bad["issue"] == "unserved" and not calls
    api.post(path + "/messages", json={"revision": 1, "text": "560038"})
    assert api.post(path).json()["address"] == FIELDS
    with db.connect() as conn:
        stored = conn.scalar(select(chats.c.state))
        assert "encrypted_draft" in stored and "Library" not in str(stored)
    assert api.post(path + "/messages", json={"revision": 1, "text": "yes"}).status_code == 409
    assert not calls
    pending = api.post(path + "/messages", json={"revision": 2, "text": "yes"}).json()
    assert pending["status"] == "pending" and "address" not in pending
    done = api.post(path + "/retry", json={"revision": 3}).json()
    assert done["status"] == "collecting" and done["address_verified"] and calls[0] == calls[1]
    assert done["queue_status"] == "awaiting_delivery" and done["flow"] == "reattempt"
    assert "address_action_id" not in done and "action_id" not in done
    assert "Library" not in str(done)
    with db.connect() as conn:
        assert "encrypted_draft" not in conn.scalar(select(chats.c.state))
    db.dispose()


@pytest.mark.parametrize("served,match", [(True, True), (True, False), (False, False)])
def test_live_contract_and_readback(monkeypatch, served, match):
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    state = address.opening("en", "Bengaluru")
    address.turn(state, "", lambda _: None, FIELDS)
    address.turn(state, "yes", lambda _: None)
    writes = []

    def handle(req):
        if req.method == "POST":
            assert req.url.path == "/v1/shipments/A1/address"
            assert json.loads(req.content) == FIELDS
            writes.append(req.headers["Idempotency-Key"])
            if len(writes) == 1:
                raise httpx.ReadTimeout("Lost response")
            return httpx.Response(200, json={})
        if req.url.path == "/v1/pincodes/560038":
            return httpx.Response(200, json=dict(pincode="560038", valid=True, serviceable=served))
        actual = FIELDS if match else dict(FIELDS, landmark="Different")
        return httpx.Response(200, json={"awb": "A1", "status": "NDR", "address": actual if writes else {}})

    with httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handle)) as client:
        assert tms.apply_action(client, "A1", state) is match
    assert writes == ([state["action_id"]] * 2 if served else [])
