import httpx
import pytest
from sqlalchemy import create_engine

from app import conversations, followup, tms
from app.db import get_snapshot, save_snapshot
from app.replies import COPY, LANGUAGES

PATH = "/api/conversations/N1"


@pytest.fixture
def demo(monkeypatch, tmp_path, staff_client):
    db = create_engine(f"sqlite:///{tmp_path / 'followup.sqlite'}")
    case = dict(ndr_id="N1", awb="A1", brand="Demo", reason="CUSTOMER_NOT_REACHABLE",
                attempt=1, attempted_at="2026-12-25", payment="COD", language="en")
    save_snapshot([case], db)
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setenv("REMINDER_AFTER_SECONDS", "10")
    monkeypatch.setenv("ESCALATE_AFTER_SECONDS", "20")
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    shipment = dict(awb="A1", status="NDR", opted_out=False, next_attempt=None)
    report = dict(awb="A1", ndr_id="N1", status="open")
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.method == "POST":
            assert request.url.path == "/v1/shipments/A1/opt-out"
            shipment["opted_out"] = True
        elif request.url.path == "/v1/ndr":
            assert request.url.params["awb"] == "A1"
            return httpx.Response(200, json={"data": [report]})
        else:
            assert request.url.path == "/v1/shipments/A1"
        return httpx.Response(200, json=shipment)

    monkeypatch.setattr(tms, "sandbox", lambda: httpx.Client(
        base_url="https://example.test", transport=httpx.MockTransport(handle)))
    api = staff_client
    opened = api.post(PATH).json()
    assert len(opened["messages"]) == 1
    yield api, db, opened["followup"]["opened_at"], shipment, report, calls
    db.dispose()


def tick(demo, offset):
    api, db, start, *_ = demo
    followup.run_due(db, clock=lambda: start + offset)
    return api.get(PATH).json()


def send(api, revision, text):
    return api.post(PATH + "/messages", json=dict(revision=revision, text=text))


def desk(api, revision, action):
    return api.post(PATH + "/desk", json=dict(revision=revision, action=action))


def test_one_reminder_then_desk_even_after_restart(demo):
    api, db, start, _, _, calls = demo
    assert tick(demo, 9)["revision"] == 0 and not calls
    reminder = tick(demo, 10)
    assert reminder["queue_status"] == "reminded"
    assert reminder["followup"]["due_at"] == start + 30
    assert get_snapshot(db)["cases"][0]["chat_status"] == "reminded"
    db.dispose()
    assert api.post(PATH).json() == reminder == tick(demo, 29)
    escalated = tick(demo, 30)
    assert escalated["status"] == "escalated"
    assert "due_at" not in escalated["followup"]
    assert api.get("/api/conversations").json() == {"N1": "escalated"}
    assert len(escalated["messages"]) == 2 and "action_id" not in escalated
    assert tick(demo, 10000) == escalated and len(calls) == 4


def test_downtime_does_not_skip_customer_wait(demo):
    reminder = tick(demo, 900)
    assert reminder["queue_status"] == "reminded"
    assert tick(demo, 919) == reminder
    assert tick(demo, 920)["status"] == "escalated"


@pytest.mark.parametrize("offset", [1, 10])
def test_reply_cancels_timer_even_from_open_tab(demo, offset):
    api, *_ = demo
    tick(demo, offset)
    reply = send(api, 0, "morning").json()
    assert reply["slot"] == "morning" and "due_at" not in reply["followup"]
    assert tick(demo, 10000) == reply


@pytest.mark.parametrize("when", [0, 10, 30])
def test_stop_before_or_after_handoff(demo, when):
    api, *_ = demo
    if when:
        tick(demo, 10)
    tick(demo, when)
    stopped = send(api, 0, "STOP").json()
    assert stopped["status"] == "opted_out" and stopped["synced"]
    assert tick(demo, 900) == stopped
    assert desk(api, stopped["revision"], "takeover").status_code == 409


def test_late_reply_takeover_and_close(demo):
    api, *_ = demo
    tick(demo, 10)
    tick(demo, 30)
    late = send(api, 2, "tomorrow evening 9876543210").json()
    assert send(api, 2, "tomorrow evening 9876543210").status_code == 409
    assert late["status"] == "escalated" and "9876543210" not in str(late)
    assert late["messages"][-1]["sender"] == "customer" and not late["date"]
    assert desk(api, 3, "desk_ack").status_code == 409
    assert desk(api, 3, "takeover").json()["status"] == "human"
    assert desk(api, 3, "takeover").status_code == 409
    assert desk(api, 4, "desk_ack").json()["messages"][-1]["sender"] == "desk"
    assert desk(api, 4, "desk_ack").status_code == 409
    assert desk(api, 5, "promise_discount").status_code == 422
    assert send(api, 5, "yes").json()["messages"][-1]["sender"] == "customer"
    assert desk(api, 6, "close").json()["status"] == "closed"
    assert tick(demo, 900)["revision"] == 7


def test_manual_takeover_silences_bot_and_retains_stop(demo):
    api, *_ = demo
    assert desk(api, 0, "takeover").json()["status"] == "human"
    assert tick(demo, 500)["revision"] == 1
    assert send(api, 1, "tomorrow evening").json()["messages"][-1]["sender"] == "customer"
    assert send(api, 1, "STOP").json()["status"] == "opted_out"
    assert desk(api, 4, "desk_time").status_code == 409


@pytest.mark.parametrize("change,expected", [
    ({"opted_out": True}, "opted_out"), ({"status": "RTO_CONFIRMED"}, "closed"),
    ({"next_attempt": {"slot": "morning"}}, "closed"),
])
def test_no_reminder_for_ineligible_shipment(demo, change, expected):
    demo[3].update(change)
    state = tick(demo, 10)
    assert state["status"] == expected and len(state["messages"]) == 1
    assert "due_at" not in state["followup"]


def test_changed_report_blocks_desk_messages(demo):
    api, _, _, _, report, _ = demo
    desk(api, 0, "takeover")
    report["ndr_id"] = "N2"
    assert desk(api, 1, "desk_ack").status_code == 409
    assert len(api.get(PATH).json()["messages"]) == 1


def test_other_report_stop_blocks_outstanding_reminder(demo):
    api, db, _, _, _, calls = demo
    save_snapshot([dict(ndr_id="N2", awb="A1", brand="Demo", reason="CUSTOMER_NOT_REACHABLE",
                        attempt=2, attempted_at="2026-12-25", payment="COD", language="hi")], db)
    api.post("/api/conversations/N2")
    api.post("/api/conversations/N2/messages", json={"revision": 0, "text": "STOP"})
    calls.clear()
    result = tick(demo, 10)
    assert result["status"] == "closed" and len(result["messages"]) == 1 and not calls


def test_timeout_then_retry_without_duplicate(demo, monkeypatch):
    def timeout(*args):
        raise httpx.ReadTimeout("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(tms, "contact_status", timeout)
        pending = tick(demo, 10)
    assert len(pending["messages"]) == 1 and tick(demo, 69) == pending
    assert tick(demo, 70)["queue_status"] == "reminded"
    assert tick(demo, 90)["status"] == "escalated"


@pytest.mark.parametrize("race", ["reply", "second_worker", "stop", "takeover"])
def test_stale_worker_cannot_overwrite_newer_revision(demo, monkeypatch, race):
    api, *_ = demo
    real = tms.contact_status

    def during_read(*args):
        monkeypatch.setattr(tms, "contact_status", real)
        if race == "second_worker":
            tick(demo, 10)
        elif race == "takeover":
            desk(api, 0, "takeover")
        else:
            send(api, 0, "STOP" if race == "stop" else "morning")
        return "open"

    monkeypatch.setattr(tms, "contact_status", during_read)
    result = tick(demo, 10)
    assert result["revision"] == (2 if race == "stop" else 1)
    assert ("reminded_at" in result["followup"]) == (race == "second_worker")


@pytest.mark.parametrize("text", ["STOP", "evening"])
def test_reminder_commits_while_customer_replies(demo, monkeypatch, text):
    api, *_ = demo
    save = conversations.save

    def race(*args, **kwargs):
        monkeypatch.setattr(conversations, "save", save)
        tick(demo, 10)
        return save(*args, **kwargs)

    monkeypatch.setattr(conversations, "save", race)
    result = send(api, 0, text).json()
    assert "due_at" not in result["followup"]
    assert result["status"] == ("opted_out" if text == "STOP" else "collecting")
    assert tick(demo, 1000) == result


@pytest.mark.parametrize("lang", LANGUAGES)
def test_localized_single_reminder(lang):
    state = dict(status="collecting", language=lang, messages=[])
    followup.arm(state, 0)
    assert followup.advance(state, state["followup"]["due_at"])
    assert state["messages"][0]["text"] == COPY["reminder"][LANGUAGES.index(lang)]
    assert followup.advance(state, state["followup"]["due_at"])
    assert not followup.advance(state, 10**10)
    assert len(state["messages"]) == 1
