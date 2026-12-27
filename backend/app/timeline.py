"""Read one AWB across all its delivery attempts, including archived reports."""
from bisect import bisect_right
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from . import activity, analytics, tms
from .conversations import no_cache
from .db import chats, checks, engine, history, outreach
from .followup import CONTACT_ERRORS
from .replies import COPY, SLOTS

router = APIRouter(prefix="/api/shipments", dependencies=[Depends(no_cache)])


def legacy_kind(message, state, index):
    """Recognize old approved templates without ever returning the text."""
    if index == 0:
        return "automatic_greeting" if state.get("automatic") else "greeting"
    if message["sender"] == "customer":
        return activity.customer_kind(message)
    for key, translations in COPY.items():
        for i, template in enumerate(translations):
            slot = SLOTS.get(state.get("slot"))
            if message["text"] == template.format(day=state.get("date"), slot=slot[i] if slot else "",
                                                  amount=state.get("amount")):
                return key
    return "reply"


def read_timeline(database, awb):
    with database.connect() as conn:
        reports = conn.execute(select(history).where(history.c.awb == awb)
                               .order_by(history.c.attempt, history.c.ndr_id)).all()
        if not reports:
            raise HTTPException(404, "No delivery history for this AWB.")
        ids = [r.ndr_id for r in reports]
        proof = conn.execute(select(checks).where(checks.c.awb == awb)).first()
        traces = {r.ndr_id: r for r in conn.execute(select(outreach).where(outreach.c.ndr_id.in_(ids)))}
        states = {r.ndr_id: r.state for r in conn.execute(select(chats).where(chats.c.ndr_id.in_(ids)))}
        entries = defaultdict(list)
        for row in conn.execute(select(activity.events).where(activity.events.c.ndr_id.in_(ids))
                                .order_by(activity.events.c.id)):
            entries[row.ndr_id].append(row)

    events = []
    attempts = []
    failures = defaultdict(list)

    def add(report, at, source, kind, staff=None, slot=None):
        event = dict(at=at, source=source, kind=kind, staff=staff, slot=slot,
                     ndr_id=report.ndr_id if report else None, attempt=report.attempt if report else None)
        events.append(event)
        return event

    for report in reports:
        ndr = report.ndr_id
        try:
            at = analytics.timestamp(report.attempted_at)
        except (ValueError, TypeError):
            at = None
        failure = add(report, at, "report", "DELIVERY_FAILED")
        failure["reason"] = report.reason
        if at is not None:
            attempts.append((at, report))
            failures[at].append(failure)
        trace = traces.get(ndr)
        if trace:
            add(report, trace.detected_at, "system", "detected")
            if trace.result == "overdue" and not any(e.kind == "outreach_overdue" for e in entries[ndr]):
                add(report, trace.deadline, "system", "outreach_overdue")

        recorded = set()
        kinds = set()
        for entry in entries[ndr]:
            add(report, entry.at, entry.source, entry.kind, entry.staff, entry.slot)
            recorded.add(entry.message_index)
            kinds.add(entry.kind)
        state = states.get(ndr, {})
        timer = state.get("followup", {})
        # Messages created before activity logging only have times for certain milestones.
        for index, message in enumerate(state.get("messages", [])):
            if index in recorded:
                continue
            kind = legacy_kind(message, state, index)
            when = timer.get("opened_at") if index == 0 else None
            if kind == "reminder":
                when = timer.get("reminded_at")
            add(report, when, message["sender"], kind)
        for key, source, kind in (("escalated_at", "system", "escalated"), ("taken_at", "desk", "takeover")):
            if key in timer and kind not in kinds:
                add(report, timer[key], source, kind)

    attempts.sort(key=lambda pair: pair[0])
    starts = [at for at, _ in attempts]
    for at, kind in proof.events if proof else []:
        # Match one-to-one. Keep two distinct attempts even if their timestamps coincide.
        if kind == "DELIVERY_FAILED" and failures[at]:
            failures[at].pop(0)["source"] = "tms"
            continue
        pos = bisect_right(starts, at) - 1
        add(attempts[pos][1] if pos >= 0 else None, at, "tms", kind)
    events.sort(key=lambda event: (event["at"] is None, event["at"] or 0))
    return {"awb": awb, "brand": reports[-1].brand, "reports": len(reports),
            "checked_at": proof.checked_at if proof else None, "events": events}


@router.get("/{awb}/timeline")
def get_timeline(awb: str):
    return read_timeline(engine, awb)


@router.post("/{awb}/timeline/refresh")
def refresh(awb: str):
    # Only known shipments in this installation can trigger a rate-limited TMS read.
    with engine.connect() as conn:
        if not conn.scalar(select(history.c.ndr_id).where(history.c.awb == awb)):
            raise HTTPException(404, "No delivery history for this AWB.")
    try:
        with tms.sandbox() as client:
            shipment = tms.request(client, "GET", f"/v1/shipments/{awb}").json()
        analytics.cache_timeline(engine, awb, shipment)
    except CONTACT_ERRORS:
        raise HTTPException(503, "Could not verify the TMS history. Saved events are unchanged.") from None
    return read_timeline(engine, awb)
