from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select

from app import conversations, followup, intake, tms
from app.db import chats, get_snapshot, history, metadata, outreach, retire_report, save_snapshot
from app.replies import COPY, LANGUAGES
from app.sync import public_fields
from app.timeline import read_timeline

NOW = 1798215524


def event(ndr="N1", age=5, reason="CUSTOMER_NOT_REACHABLE", lang="hinglish"):
    return dict(ndr_id=ndr, awb="A1", reason_code=reason, brand="Demo", attempt_no=1,
                attempted_at=datetime.fromtimestamp(NOW - age, timezone.utc).isoformat(),
                payment_mode="COD", customer={"preferred_language": lang, "phone": "PRIVATE"},
                address={"line1": "PRIVATE"})


@pytest.fixture
def demo(monkeypatch, tmp_path):
    db = create_engine(f"sqlite:///{tmp_path / 'intake.sqlite'}")
    metadata.create_all(db)
    monkeypatch.setattr(conversations, "engine", db)
    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    monkeypatch.setenv("REMINDER_AFTER_SECONDS", "300")
    rows = [event()]
    shipment = dict(awb="A1", status="NDR", opted_out=False, next_attempt=None, payment_mode="COD",
                    cod_amount=349, address={"city": "Pune"})
    report = dict(awb="A1", ndr_id="N1", status="open", reason_code="CUSTOMER_NOT_REACHABLE")
    pages = []

    def handle(req):
        assert req.method == "GET"
        if req.url.path == "/v1/shipments/A1":
            return httpx.Response(200, json=shipment)
        assert req.url.path == "/v1/ndr"
        if "awb" in req.url.params:
            assert req.url.params["awb"] == "A1"
            return httpx.Response(200, json={"data": [report]})
        assert req.url.params["status"] == "open"
        page = int(req.url.params["page"])
        pages.append(page)
        return httpx.Response(200, json={"data": rows[(page-1)*50:page*50], "total": len(rows),
                                         "page": page, "next_page": page + 1 if page * 50 < len(rows) else None})

    monkeypatch.setattr(tms, "sandbox", lambda: httpx.Client(
        base_url="https://example.test", transport=httpx.MockTransport(handle)))
    yield db, rows, shipment, report, pages
    db.dispose()


def poll(db, now=NOW):
    intake.scan_page(db, lambda: now)
    intake.dispatch(db, lambda: now)
    return intake.monitor(db)["counts"]


def test_duplicate_poll_reopen_and_full_import_preserve_one_timer(demo, staff_client):
    db, rows, *_ = demo
    rows.append(event())
    assert poll(db) == {"sent": 1}
    db.dispose()
    save_snapshot([public_fields(rows[0])], db)
    assert poll(db, NOW + 20) == {"sent": 1}
    chat = staff_client.post("/api/conversations/N1").json()
    assert chat["automatic"] and chat["revision"] == 0 and len(chat["messages"]) == 1
    assert chat["followup"]["due_at"] == NOW + 300
    case = get_snapshot(db)["cases"][0]
    assert case["outreach"]["opened_at"] == NOW and case["chat_status"] == "collecting"
    assert "PRIVATE" not in str(case) + str(chat)
    followup.run_due(db, lambda: NOW + 300)
    assert get_snapshot(db)["cases"][0]["chat_status"] == "reminded"
    history = read_timeline(db, "A1")
    assert [e["kind"] for e in history["events"]] == [
        "DELIVERY_FAILED", "detected", "automatic_greeting", "reminder"]


def test_edges_and_middle_pages_are_covered_even_after_restart(demo):
    db, rows, _, _, pages = demo
    rows[:] = [event(age=4000)] * 451
    rows[302] = event()
    rows[-1] = dict(event("N2"), awb="A2")
    for n in range(12):
        intake.scan_page(db, lambda: NOW + n)
        db.dispose()
    assert pages[:3] == [1, 10, 2] and set(pages) == set(range(1, 11))
    assert intake.monitor(db)["counts"] == {"queued": 2}


def test_sweep_archives_only_after_complete_scan_and_preserves_due_timer(demo):
    db, rows, *_ = demo
    assert poll(db) == {"sent": 1}
    save_snapshot([public_fields(event()), public_fields(event("old", age=5000))], db)
    before = get_snapshot(db)
    rows.extend(event(f"N{i}", age=4000) for i in range(2, 52))
    sweep = intake.QueueSweep()
    # First poll above read a single page. A fresh rotation must see both new pages.
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert get_snapshot(db) == before
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    after = get_snapshot(db)
    assert after["updated_at"] != before["updated_at"]
    assert {c["ndr_id"] for c in after["cases"]} == {r["ndr_id"] for r in rows}
    assert intake.monitor(db)["counts"] == {"sent": 1}
    with db.connect() as conn:
        assert "old" in conn.scalars(select(history.c.ndr_id)).all()
        assert conn.scalar(select(chats.c.state))["followup"]["due_at"] == NOW + 300


def test_sweep_preserves_last_snapshot_on_malformed_and_duplicate_pages(demo):
    db, rows, *_ = demo
    save_snapshot([public_fields(event("existing"))], db)
    before = get_snapshot(db)
    sweep = intake.QueueSweep()
    rows[:] = [{"attempted_at": "invalid"}]
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert get_snapshot(db) == before
    rows[:] = [event(age=4000), event(age=4000)]
    with pytest.raises(ValueError, match="shifted"):
        intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert get_snapshot(db) == before
    rows.clear()
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert get_snapshot(db)["cases"] == []


def test_sweep_discards_older_pages_when_a_booking_commits(demo):
    db, rows, *_ = demo
    rows[:] = [event(f"N{i}", age=4000) for i in range(51)]
    save_snapshot([public_fields(r) for r in rows], db)
    sweep = intake.QueueSweep()
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    with db.begin() as conn:
        retire_report(conn, "N0")
    rows[0] = event("replacement", age=4000)
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert len(get_snapshot(db)["cases"]) == 50
    intake.scan_page(db, lambda: NOW, sweep=sweep)
    assert {c["ndr_id"] for c in get_snapshot(db)["cases"]} == {r["ndr_id"] for r in rows}


def test_sweep_resets_after_total_changes_or_incomplete_page():
    sweep = intake.QueueSweep()
    rows = [public_fields(event(str(i))) for i in range(51)]
    first = {"data": rows[:50], "page": 1, "total": 52, "next_page": 2}
    last = {"data": rows[50:], "page": 2, "total": 51, "next_page": None}
    assert sweep.collect(1, first, rows[:50], None) is None
    assert sweep.collect(2, last, rows[50:], None) is None
    first["total"] = 51
    assert sweep.collect(1, first, rows[:49], None) is None
    assert sweep.collect(1, first, rows[:50], None) is None
    assert len(sweep.collect(2, last, rows[50:], None)) == 51


@pytest.mark.parametrize("reason,key,lang", [
    ("CUSTOMER_NOT_REACHABLE", "start", "hinglish"), ("FUTURE_DELIVERY_REQUESTED", "start", "en"),
    ("CUSTOMER_REFUSED", "refusal_start", "hi"), ("ADDRESS_ISSUE", "address_start", "ta"),
    ("COD_NOT_READY", "payment_start", "hi"),
])
def test_routing_and_languages(demo, reason, key, lang):
    db, rows, _, report, _ = demo
    rows[0] = event(reason=reason, lang=lang)
    report["reason_code"] = reason
    assert poll(db) == {"sent": 1}
    with db.connect() as conn:
        state = conn.scalar(select(chats.c.state))
    assert state["messages"][0]["text"] == COPY[key][LANGUAGES.index(lang)].format(amount="349")
    if reason == "ADDRESS_ISSUE":
        assert "encrypted_draft" in state and "Pune" not in str(state)


@pytest.mark.parametrize("change,result", [
    ({"opted_out": True}, "opted_out"), ({"next_attempt": {"slot": "morning"}}, "closed"),
    ({"status": "RTO_CONFIRMED"}, "closed"), ({"awb": "wrong"}, "retry"),
])
def test_suppress_if_ineligible(demo, change, result, staff_client):
    db, _, shipment, *_ = demo
    shipment.update(change)
    assert poll(db) == {result: 1}
    assert staff_client.post("/api/conversations/N1").status_code == 409
    with db.connect() as conn:
        assert not conn.scalar(select(chats.c.ndr_id))


@pytest.mark.parametrize("change", [dict(status="closed"), dict(ndr_id="N2"), dict(reason_code="ADDRESS_ISSUE")])
def test_verify_exact_open_report(demo, change):
    db, _, _, report, _ = demo
    report.update(change)
    assert poll(db) == {"closed": 1}


def test_first_run_ignores_history_and_flags_missed_deadline(demo):
    db, rows, *_ = demo
    rows[:] = [event(age=1801), event(age=-10), {"attempted_at": "invalid"}]
    assert poll(db) == {}
    assert get_snapshot(db)["cases"] == []
    assert poll(db, NOW + 1900) == {"overdue": 1}
    assert get_snapshot(db)["cases"][0]["chat_status"] is None


def test_bad_record_does_not_block_the_page(demo):
    db, rows, *_ = demo
    rows.insert(0, dict(event("N2"), awb=[]))
    assert poll(db) == {"sent": 1}
    assert intake.monitor(db)["error"] == "Incomplete reports skipped"


def test_existing_manual_chat_is_not_restarted(demo, staff_client):
    db, rows, *_ = demo
    save_snapshot([public_fields(rows[0])], db)
    api = staff_client
    original = api.post("/api/conversations/N1").json()
    assert poll(db) == {}
    assert api.get("/api/conversations/N1").json() == original


def test_delayed_verification_does_not_send_late(demo):
    db, *_ = demo
    intake.scan_page(db, lambda: NOW)
    times = iter([NOW, NOW, NOW + 1800])
    intake.dispatch(db, lambda: next(times))
    assert intake.monitor(db)["counts"] == {"overdue": 1}


def test_uncertain_contact_retries_without_redetecting(demo, monkeypatch):
    db, *_ = demo
    def fail(*args):
        raise httpx.ReadTimeout("unavailable")
    with monkeypatch.context() as p:
        p.setattr(tms, "contact_check", fail)
        assert poll(db) == {"retry": 1}
    intake.dispatch(db, lambda: NOW + 29)
    assert intake.monitor(db)["counts"] == {"retry": 1}
    intake.dispatch(db, lambda: NOW + 30)
    assert intake.monitor(db)["counts"] == {"sent": 1}


@pytest.mark.parametrize("status,result", [("opted_out", "opted_out"), ("human", "active"),
                                          ("collecting", "active")])
def test_no_parallel_outreach_on_same_shipment(demo, status, result):
    db, *_ = demo
    with db.begin() as conn:
        conn.execute(chats.insert().values(ndr_id="N0", awb="A1", state={"status": status}, revision=0))
    assert poll(db) == {result: 1}


def test_concurrent_worker_wins_once(demo, monkeypatch):
    db, *_ = demo
    original = tms.contact_check
    def race(*args):
        monkeypatch.setattr(tms, "contact_check", original)
        intake.dispatch(db, lambda: NOW + 1)
        return original(*args)
    monkeypatch.setattr(tms, "contact_check", race)
    assert poll(db) == {"sent": 1}
    with db.connect() as conn:
        assert conn.scalar(select(outreach.c.opened_at)) == NOW + 1
        assert len(conn.execute(select(chats)).all()) == 1
