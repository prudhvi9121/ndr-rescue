"""Exercise both confirmations through FastAPI with an isolated TMS."""
import json
from datetime import date

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine

from app import conversations, tms
from app.timeline import read_timeline
from app.db import chats, get_snapshot, save_snapshot

PATH = "/api/conversations/N1"
ADDRESS = dict(line1="Flat 204, Pilot Apartments", landmark="Example Library",
               city="Bengaluru", pincode="560038")


@pytest.fixture
def demo(tmp_path, monkeypatch, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'combined.sqlite'}")
    save_snapshot([dict(ndr_id="N1", awb="A1", brand="Demo", reason="ADDRESS_ISSUE",
                        attempt=1, attempted_at="2026-12-25", payment="COD", language="en")], db)
    monkeypatch.setenv("ADDRESS_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(conversations, "engine", db)
    for module in (conversations, tms):
        monkeypatch.setattr(module, "today_ist", lambda: date(2026, 12, 25))
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    shipment = dict(awb="A1", address={"city": "Bengaluru"}, status="NDR", timeline=[])
    writes = []

    def handler(req):
        if req.url.path == "/v1/pincodes/560038":
            return httpx.Response(200, json=dict(pincode="560038", valid=True, serviceable=True))
        if req.method == "GET":
            assert req.url.path == "/v1/shipments/A1"
            return httpx.Response(200, json=shipment)
        action = req.url.path.split("/")[-1]
        writes.append((action, req.headers["Idempotency-Key"]))
        body = json.loads(req.content)
        if action == "address":
            assert body == ADDRESS
            shipment.update(address=body, timeline=[dict(at="2026-12-25T10:00:00Z", event="ADDRESS_UPDATED")])
        elif action == "reattempt":
            assert body["date"] == "2026-12-26" and body["slot"] == "evening"
            if shipment.get("simulate_failure"):
                raise httpx.ReadTimeout("TMS unavailable")
            shipment.update(status="REATTEMPT_SCHEDULED", next_attempt=body)
        elif action == "opt-out":
            shipment.update(opted_out=True)
        else:
            pytest.fail(action)
        return httpx.Response(200, json={})

    def sandbox():
        return httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(tms, "sandbox", sandbox)
    yield staff_client, shipment, writes, db
    db.dispose()


def send(api, revision, text):
    result = api.post(PATH + "/messages", json={"revision": revision, "text": text})
    assert result.status_code == 200
    return result.json()


def confirm_address(api):
    assert api.post(PATH).json()["flow"] == "address"
    assert api.post(PATH + "/address", json={**ADDRESS, "revision": 0}).json()["status"] == "confirming"
    chat = send(api, 1, "Yes")
    assert chat["revision"] == 3 and chat["flow"] == "reattempt" and chat["address_verified"]
    assert chat["date"] is None and chat["slot"] is None
    assert "Pilot Apartments" not in str(chat)
    return chat


def test_return_clears_saved_draft_and_rejects_stale_confirmation(demo):
    api, _, writes, db = demo
    api.post(PATH).raise_for_status()
    api.post(PATH + "/address", json={**ADDRESS, "revision": 0}).raise_for_status()
    proposal = send(api, 1, "I never ordered this")
    assert proposal["flow"] == "rto" and proposal["status"] == "confirming"
    assert "address" not in proposal and "report_reason" not in proposal
    with db.connect() as conn:
        saved = conn.scalar(chats.select().with_only_columns(chats.c.state))
        assert "encrypted_draft" not in saved and saved["report_reason"] == "ADDRESS_ISSUE"
    assert api.post(PATH + "/messages", json={"revision": 1, "text": "yes"}).status_code == 409
    assert send(api, 2, "Keep order")["flow"] == "address"
    assert send(api, 3, "yes")["status"] == "collecting"
    assert not writes


def test_two_confirmations_and_independent_retries(demo):
    api, shipment, writes, db = demo
    chat = confirm_address(api)
    assert api.post(PATH).json() == chat
    assert get_snapshot(db)["cases"][0]["chat_status"] == "awaiting_delivery"
    assert api.post(PATH + "/address", json={**ADDRESS, "revision": 3}).status_code == 409
    assert send(api, 3, "yes")["status"] == "collecting"
    assert send(api, 4, "Sunday morning")["date"] is None
    assert send(api, 5, "kal subah")["slot"] == "morning"
    assert send(api, 6, "shaam")["slot"] == "evening"
    assert api.post(PATH + "/messages", json={"text": "yes", "revision": 6}).status_code == 409
    assert len(writes) == 1 and writes[0][0] == "address"
    shipment["simulate_failure"] = True
    pending = send(api, 7, "Haan")
    assert pending["status"] == "pending" and pending["address_verified"]
    assert api.post(PATH).json() == pending
    shipment["simulate_failure"] = False
    done = api.post(PATH + "/retry", json={"revision": 8}).json()
    assert done["status"] == "scheduled" and done["revision"] == 9
    assert api.post(PATH).json() == done
    assert get_snapshot(db)["cases"] == []
    assert api.get("/api/conversations").json()["N1"] == "scheduled"
    assert len(writes) == 5 and len(set(writes[1:])) == 1
    assert writes[1][0] == "reattempt" and writes[0][1] != writes[1][1]
    history = read_timeline(db, shipment["awb"])
    kinds = [event["kind"] for event in history["events"]]
    assert kinds.count("ADDRESS_UPDATED") == 1
    assert kinds.count("confirmed_address") == kinds.count("confirmed_reattempt") == 1
    assert kinds.index("coverage_verified") < kinds.index("confirmed_address") < kinds.index("updated")
    assert kinds.index("sync_unverified") < kinds.index("sync_retry") < kinds.index("scheduled")
    assert "Pilot Apartments" not in str(history) and writes[0][1] not in str(history)
    assert api.post(PATH + "/retry", json={"revision": 9}).status_code == 409


def test_external_address_change_blocks_delivery(demo):
    api, shipment, writes, _ = demo
    confirm_address(api)
    send(api, 3, "tomorrow evening")
    shipment["timeline"].append(dict(at="2026-12-25T11:00:00Z", event="ADDRESS_UPDATED"))
    assert send(api, 4, "yes")["status"] == "review"
    assert len(writes) == 1


def test_stop_between_stages(demo):
    api, _, writes, _ = demo
    confirm_address(api)
    stopped = send(api, 3, "STOP")
    assert stopped["synced"] and stopped["messages"][-1]["sender"] == "customer"
    assert [action for action, _ in writes] == ["address", "opt-out"]


def test_legacy_address_only_chat_resumes_without_writes(demo):
    api, _, writes, db = demo
    with db.begin() as conn:
        conn.execute(chats.insert().values(ndr_id="N1", awb="A1", revision=5, state={
            "flow": "address", "status": "updated", "messages": [], "language": "ta", "action_id": "prior"}))
    chat = api.post(PATH).json()
    assert chat["queue_status"] == "awaiting_delivery" and chat["language"] == "ta"
    assert len(chat["messages"]) == 1 and api.post(PATH).json() == chat
    proposal = send(api, 5, "நாளை மாலை")
    assert proposal["status"] == "confirming" and len(proposal["messages"]) == 3
    assert not writes
