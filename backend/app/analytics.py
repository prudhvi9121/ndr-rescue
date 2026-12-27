"""Operations metrics. Reading the dashboard never calls TMS or starts a chat."""
import time
from collections import Counter, defaultdict
from datetime import datetime
from statistics import median
from threading import Lock

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from . import tms
from .agent import IST
from .db import chats, checks, engine, feed, history, outreach, totals
from .followup import CONTACT_ERRORS

router = APIRouter(prefix="/api/analytics")
refresh_lock = Lock()
BOOKED = "REATTEMPT_SCHEDULED"
RETURN = "RTO_CONFIRMED"
DELIVERED = {"DELIVERED", "DELIVERY_SUCCESSFUL"}
RETURNED = {"RTO_DELIVERED", "RETURNED_TO_ORIGIN", "RETURNED"}
RECOVERY = {BOOKED, "ADDRESS_UPDATED", "PAYMENT_COMPLETED"}
ALLOWED = RECOVERY | DELIVERED | RETURNED | {RETURN, "DELIVERY_FAILED", "PAYMENT_LINK_SENT"}
TMS_EVENTS = ALLOWED | {"SHIPMENT_CREATED", "PICKED_UP", "IN_TRANSIT", "OUT_FOR_DELIVERY",
                        "NDR_CREATED", "OPTED_OUT", "CUSTOMER_OPTED_OUT", "OPT_OUT",
                        "PAYMENT_MODE_CHANGED", "PAYMENT_RECEIVED", "PAYMENT_FAILED",
                        "RTO_INITIATED", "RTO_IN_TRANSIT", "CANCELLED"}


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Missing timezone")
    return dt.timestamp()


def timeline(shipment, awb):
    if shipment["awb"] != awb or not isinstance(shipment["timeline"], list):
        raise ValueError("Shipment mismatch")
    # Never persist TMS notes, payloads, customer fields or payment URLs.
    events = []
    for event in shipment["timeline"]:
        name = event["event"]
        if not isinstance(name, str) or not name:
            raise ValueError("Missing event type")
        events.append((timestamp(event["at"]), name if name in TMS_EVENTS else "OTHER"))
    return sorted(events, key=lambda pair: pair[0])


def cache_timeline(database, awb, shipment, clock=time.time):
    # Validate the complete response before replacing the last successful snapshot.
    events = timeline(shipment, awb)
    with database.begin() as conn:
        conn.execute(checks.delete().where(checks.c.awb == awb))
        conn.execute(checks.insert().values(awb=awb, events=events, checked_at=clock()))


def reconcile(database, clock=time.time):
    # Check the least recently seen AWBs first. Bound each refresh to protect
    # the shared rate limit and let larger installations refresh in batches.
    with database.connect() as conn:
        shipments = select(chats.c.awb).distinct().subquery()
        awbs = conn.scalars(select(shipments.c.awb).outerjoin(checks, checks.c.awb == shipments.c.awb)
                            .order_by(checks.c.checked_at.asc().nulls_first(), shipments.c.awb)).all()
    failed = verified = 0
    with tms.sandbox() as client:
        counts = {}
        for status in ("open", "closed"):
            page = tms.request(client, "GET", "/v1/ndr",
                               params={"status": status, "page": 1, "per_page": 50}).json()
            counts[status] = int(page["total"])
        with database.begin() as conn:
            conn.execute(totals.delete())
            conn.execute(totals.insert().values(id=1, checked_at=clock(), **counts))
        for awb in awbs[:12]:
            try:
                shipment = tms.request(client, "GET", f"/v1/shipments/{awb}").json()
                cache_timeline(database, awb, shipment, clock)
            except CONTACT_ERRORS:
                failed += 1
                continue
            verified += 1
    return {"verified": verified, "failed": failed, "tracked": len(awbs)}


def ratio(numerator, denominator):
    return {"count": numerator, "total": denominator,
            "percent": round(100 * numerator / denominator, 1) if denominator else None}


def summary(database, days=0, brand=None, clock=time.time):
    now = clock()
    today = datetime.fromtimestamp(now, IST).date()
    with database.connect() as conn:
        reports = conn.execute(select(history)).all()
        conversations = {r.ndr_id: r.state for r in conn.execute(select(chats))}
        attempts = {r.ndr_id: r for r in conn.execute(select(outreach))}
        evidence = {r.awb: r for r in conn.execute(select(checks))}
        live = conn.execute(select(totals)).mappings().first()
        since = conn.scalar(select(feed.c.since))

    by_awb = defaultdict(list)
    invalid = 0
    for report in reports:
        try:
            at = timestamp(report.attempted_at)
        except (TypeError, ValueError):
            invalid += 1
            continue
        by_awb[report.awb].append((at, report))
    reasons, daily, stages = Counter(), Counter(), Counter()
    durations, recent, unresolved = [], [], []
    contacted = replies = escalated = reminded = waiting = 0
    measured = on_time = due = overdue = 0
    booked = succeeded = completed = addresses = links = returns = 0
    contacted_awbs, rescued, returned, delivered, checked = set(), set(), set(), set(), set()
    for awb, group in by_awb.items():
        group.sort(key=lambda pair: (pair[0], pair[1].ndr_id))
        proof = evidence.get(awb)
        for index, (at, report) in enumerate(group):
            date = datetime.fromtimestamp(at, IST).date()
            if (brand and report.brand != brand) or at > now or (days and (today - date).days >= days):
                continue
            reasons[report.reason] += 1
            daily[date.isoformat()] += 1
            state = conversations.get(report.ndr_id)
            trace = attempts.get(report.ndr_id)
            timer = state.get("followup", {}) if state else {}
            opened = timer.get("opened_at") or (trace.opened_at if trace else None)
            # Restrict SLA to monitored failures. Older imported demonstrations
            # lack reliable opener timestamps and predate automated first contact.
            if ((trace and trace.result in {"sent", "manual", "overdue", "queued", "retry"})
                    or (not trace and since is not None and at >= since and opened is not None)):
                if not opened and now < at + 1800:
                    due += 1
                else:
                    measured += 1
                    if opened is not None and at <= opened <= at + 1800:
                        on_time += 1
                    elif not opened:
                        overdue += 1
            if not state:
                continue
            contacted += 1
            contacted_awbs.add(awb)
            status = state["status"]
            replies += any(m["sender"] == "customer" for m in state["messages"])
            escalated += "escalated_at" in timer
            reminded += "reminded_at" in timer
            waiting += status in {"human", "escalated", "review", "pending"}
            if proof:
                checked.add(awb)
            # Restrict each attempt to its part of the parcel timeline. A new
            # failed delivery ends the preceding booking's observation window.
            end = group[index + 1][0] if index + 1 < len(group) else now + 1
            # A delivery before the chat opened cannot be credited to this team.
            start = max(at, opened or at)
            events = [(t, e) for t, e in (proof.events if proof else [])
                      if start <= t < end and t <= now]
            kinds = {e for _, e in events}
            addresses += "ADDRESS_UPDATED" in kinds
            links += "PAYMENT_LINK_SENT" in kinds
            booked += BOOKED in kinds
            returns += RETURN in kinds
            action = next((t for t, e in events if e in {BOOKED, RETURN}), None)
            final = next(((t, e) for t, e in reversed(events) if e in DELIVERED | RETURNED), None)
            if final:
                # The latest verified outcome in the selection wins for a repeated AWB.
                delivered.discard(awb)
                returned.discard(awb)
                rescued.discard(awb)
                if final[1] in DELIVERED:
                    delivered.add(awb)
                    if any(e in RECOVERY and t < final[0] for t, e in events):
                        rescued.add(awb)
                else:
                    returned.add(awb)
            if BOOKED in kinds:
                booking = next(t for t, e in events if e == BOOKED)
                result = next((e for t, e in events if t > booking and e in DELIVERED | {"DELIVERY_FAILED"}), None)
                if result or end <= now:
                    completed += 1
                    succeeded += result in DELIVERED
            if action is not None:
                durations.append(action - at)
            elif not final and status not in {"closed", "opted_out"}:
                unresolved.append(now - at)
            stage = ("delivered" if final and final[1] in DELIVERED else "returned" if final else
                     "return" if RETURN in kinds else "booked" if BOOKED in kinds else
                     "desk" if status in {"human", "escalated"} else
                     "payment" if "PAYMENT_LINK_SENT" in kinds else
                     "address" if "ADDRESS_UPDATED" in kinds else
                     "closed" if status in {"closed", "opted_out"} else "chat")
            stages[stage] += 1
            recent.append({"awb": awb, "ndr_id": report.ndr_id, "brand": report.brand, "at": at,
                           "stage": stage, "status": status, "checked_at": proof.checked_at if proof else None,
                           "contact_seconds": opened - at if opened is not None else None,
                           "resolution_seconds": action - at if action is not None else None})

    return {
        "brands": sorted({r.brand for r in reports}), "as_of": now, "tms": live,
        "reports": reasons.total(), "invalid_dates": invalid, "reasons": reasons, "daily": dict(sorted(daily.items())),
        "contacted": contacted, "replies": replies, "reminded": reminded, "escalated": escalated,
        "attention": waiting, "escalation_rate": ratio(escalated, contacted),
        "contact_sla": ratio(on_time, measured), "pending_contact": due, "overdue": overdue,
        "resolved": len(durations), "median_seconds": median(durations) if durations else None,
        "oldest_seconds": max(unresolved, default=None),
        "bookings": booked, "address_updates": addresses, "payment_links": links, "rto_confirmed": returns,
        "reattempt_success": ratio(succeeded, completed), "rescued": len(rescued),
        "rescue_rate": ratio(len(rescued), len(contacted_awbs)),
        "rto_rate": ratio(len(returned), len(returned | delivered)),
        "tracked": len(contacted_awbs), "checked": len(checked), "stages": stages,
        "pending_final": len(contacted_awbs - delivered - returned),
        "recent": sorted(recent, key=lambda r: r["at"], reverse=True)[:50],
    }


@router.get("")
def analytics(response: Response, days: int = Query(0, ge=0, le=365), brand: str | None = None):
    response.headers["Cache-Control"] = "no-store"
    return summary(engine, days, brand)


@router.post("/refresh")
def refresh():
    if not refresh_lock.acquire(blocking=False):
        raise HTTPException(409, "Already checking shipments")
    try:
        return reconcile(engine)
    except CONTACT_ERRORS:
        raise HTTPException(503, "Could not read sandbox reports") from None
    finally:
        refresh_lock.release()
