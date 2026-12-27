from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select

from app import analytics, tms
from app.db import chats, checks, feed, metadata, outreach, save_snapshot

NOW = datetime.fromisoformat("2026-12-25T19:00:00+00:00").timestamp()
AT = NOW - 3600


def report(n, brand="Demo", at=AT, awb=None):
    return dict(ndr_id=f"N{n}", awb=awb or f"A{n}", reason="CUSTOMER_NOT_REACHABLE",
                brand=brand, attempt=1, attempted_at=datetime.fromtimestamp(at, timezone.utc).isoformat(),
                payment="COD", language="en")


@pytest.fixture
def db(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'analytics.sqlite'}")
    metadata.create_all(engine)
    monkeypatch.setattr(analytics, "engine", engine)
    yield engine
    engine.dispose()


def add_chat(db, row, events=(), status="collecting", **timer):
    with db.begin() as conn:
        state = dict(status=status, followup=timer, messages=[{"sender": "agent", "text": "PRIVATE"}])
        conn.execute(chats.insert().values(ndr_id=row["ndr_id"], awb=row["awb"], revision=0, state=state))
        if events:
            conn.execute(checks.insert().values(awb=row["awb"], events=events, checked_at=NOW))


def read(db, **filters):
    return analytics.summary(db, clock=lambda: NOW, **filters)


def test_empty_and_unverified_denominators(db):
    for metric in ("contact_sla", "rto_rate", "reattempt_success", "escalation_rate", "rescue_rate"):
        assert read(db)[metric] == {"count": 0, "total": 0, "percent": None}
    save_snapshot([report(1)], db)
    add_chat(db, report(1), status="scheduled")
    result = read(db)
    assert result["pending_final"] == 1 and result["checked"] == 0
    assert result["rescue_rate"] == {"count": 0, "total": 1, "percent": 0.0}
    assert result["resolved"] == result["rescued"] == 0 and result["median_seconds"] is None


def test_closed_reports_survive_reimport_and_duplicate_import(db):
    save_snapshot([report(1), report(2)], db)
    add_chat(db, report(1), [(AT + 400, "RTO_CONFIRMED")])
    save_snapshot([report(2)], db)
    save_snapshot([report(2)], db)
    result = read(db)
    assert result["reports"] == 2 and result["contacted"] == result["rto_confirmed"] == 1
    assert result["resolved"] == 1 and result["rto_rate"]["percent"] is None


def test_outcomes_median_and_cost_denominator(db):
    save_snapshot([report(i) for i in range(1, 6)], db)
    add_chat(db, report(1), [(AT+20, "ADDRESS_UPDATED"), (AT+100, "REATTEMPT_SCHEDULED"),
                             (AT+200, "DELIVERED")])
    add_chat(db, report(2), [(AT+300, "REATTEMPT_SCHEDULED"), (AT+500, "DELIVERY_FAILED"),
                             (AT+600, "RTO_CONFIRMED"), (AT+700, "RETURNED_TO_ORIGIN")])
    add_chat(db, report(3), [(AT+500, "REATTEMPT_SCHEDULED")])
    add_chat(db, report(4), [(AT+20, "PAYMENT_LINK_SENT")], status="prepaid_pending")
    add_chat(db, report(5), [(AT+700, "RTO_CONFIRMED")])
    r = read(db)
    assert r["resolved"] == 4 and r["median_seconds"] == 400
    assert r["rescued"] == 1 and r["pending_final"] == 3
    assert r["rescue_rate"] == {"count": 1, "total": 5, "percent": 20.0}
    assert r["reattempt_success"] == r["rto_rate"] == {"count": 1, "total": 2, "percent": 50}
    assert r["payment_links"] == r["address_updates"] == 1


def test_multiple_failures_do_not_reuse_delivery_or_earlier_events(db):
    a, b = report(1), report(2, at=AT+500, awb="A1")
    save_snapshot([a, b], db)
    add_chat(db, a, [(AT-1, "DELIVERED"), (AT+10, "REATTEMPT_SCHEDULED"),
                     (AT+500, "DELIVERY_FAILED"), (AT+600, "REATTEMPT_SCHEDULED"),
                     (AT+700, "DELIVERED")])
    add_chat(db, b)
    r = read(db)
    assert r["rescued"] == r["tracked"] == 1
    assert r["rescue_rate"]["percent"] == 100
    assert r["bookings"] == r["resolved"] == 2
    assert r["reattempt_success"]["percent"] == 50


def test_contact_cohort_and_deadline_boundaries(db):
    save_snapshot([report(i) for i in range(1, 6)] + [report(6, at=NOW-10)], db)
    add_chat(db, report(1), opened_at=AT+1800)
    add_chat(db, report(2), opened_at=AT+1801)
    add_chat(db, report(3))
    with db.begin() as conn:
        conn.execute(feed.insert().values(id=1, since=AT-100, cursor=2, step=0, pages=1))
        for n, tag in [(4, "overdue"), (5, "opted_out"), (6, "queued")]:
            conn.execute(outreach.insert().values(ndr_id=f"N{n}", detected_at=AT+1,
                                                 deadline=AT+1800, result=tag))
    r = read(db)
    assert r["contact_sla"] == {"count": 1, "total": 3, "percent": 33.3}
    assert r["overdue"] == r["pending_contact"] == 1


def test_ist_date_and_brand_filters(db):
    save_snapshot([report(1), report(2, "Other", NOW-60), report(3, "Demo", NOW-120)], db)
    add_chat(db, report(3), status="human", escalated_at=NOW-10, reminded_at=NOW-20)
    r = read(db, days=1, brand="Demo")
    assert r["reports"] == 1 and r["daily"] == {"2026-12-26": 1}
    assert r["attention"] == r["reminded"] == r["escalated"] == 1
    assert r["escalation_rate"]["percent"] == 100


def test_no_credit_for_preexisting_delivery(db):
    save_snapshot([report(1)], db)
    add_chat(db, report(1), [(AT+5, "ADDRESS_UPDATED"), (AT+10, "DELIVERED")], opened_at=AT+20)
    assert read(db)["rescued"] == 0


def test_rescue_filters_unassisted_and_pending(db):
    old = report(1)
    recent = report(2, at=NOW - 180)
    other = report(3, brand="Other")
    save_snapshot([old, recent, other, report(4)], db)
    add_chat(db, old, [(AT + 10, "PAYMENT_COMPLETED"), (AT + 100, "DELIVERED")])
    add_chat(db, recent, [(NOW - 90, "DELIVERED")])  # No recovery action.
    add_chat(db, other, [(AT + 20, "PAYMENT_LINK_SENT")])
    save_snapshot([], db)
    assert read(db)["rescue_rate"] == {"count": 1, "total": 3, "percent": 33.3}
    assert read(db, days=1)["rescue_rate"] == {"count": 0, "total": 1, "percent": 0}
    assert read(db, brand="Demo")["rescue_rate"]["percent"] == 50
    assert read(db, brand="Other")["rescue_rate"]["percent"] == 0


def test_later_return_supersedes_delivery_once_per_awb(db):
    a, b = report(1), report(2, at=AT+500, awb="A1")
    save_snapshot([a, b], db)
    add_chat(db, a, [(AT+10, "ADDRESS_UPDATED"), (AT+60, "DELIVERED"), (AT+650, "RETURNED")])
    add_chat(db, b)
    r = read(db)
    assert r["rescue_rate"] == {"count": 0, "total": 1, "percent": 0}
    assert r["rto_rate"]["percent"] == 100


def test_refresh_only_reads_and_retains_good_snapshot_on_error(db, monkeypatch, staff_client):
    save_snapshot([report(1)], db)
    add_chat(db, report(1))
    shipment = {"awb": "A1", "phone": "PRIVATE", "timeline": [
        {"event": "REATTEMPT_SCHEDULED", "at": "2026-12-25T18:15:00Z", "note": "PRIVATE"},
        {"event": "PRIVATE", "at": "2026-12-25T18:17:00Z"}]}
    calls = []

    def handle(req):
        assert req.method == "GET"
        calls.append(req.url.path)
        if req.url.path == "/v1/ndr":
            return httpx.Response(200, json={"total": int(req.url.params["status"] == "closed")})
        return httpx.Response(200, json=shipment)

    monkeypatch.setattr(tms, "wait_for_request", lambda: None)
    monkeypatch.setattr(tms, "sandbox", lambda: httpx.Client(
        base_url="https://example.test", transport=httpx.MockTransport(handle)))
    client = staff_client
    assert client.get("/api/analytics").status_code == 200 and not calls
    assert client.post("/api/analytics/refresh").json()["verified"] == 1
    assert read(db)["bookings"] == 1 and read(db)["tms"]["closed"] == 1
    shipment["awb"] = "OTHER"
    assert client.post("/api/analytics/refresh").json()["failed"] == 1
    assert read(db)["bookings"] == 1
    assert "PRIVATE" not in client.get("/api/analytics").text
    with db.connect() as conn:
        assert "PRIVATE" not in str(conn.execute(select(checks)).all())
