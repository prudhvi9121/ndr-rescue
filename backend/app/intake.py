"""Incremental sandbox polling and first contact in the local web chat."""
import asyncio
import logging
import math
import os
import time
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import activity, address, followup, tms
from .conversations import opening_for
from .db import cases, chats, feed, outreach, remember_reports, syncs
from .sync import public_fields

WINDOW = 30 * 60
PAGE_SIZE = 50


def enabled():
    return bool(os.getenv("TMS_API_KEY")) and os.getenv("AUTO_OUTREACH", "1") == "1"


def monitor(database):
    with database.connect() as conn:
        row = conn.execute(select(feed)).first()
        counts = dict(conn.execute(select(outreach.c.result, func.count()).group_by(outreach.c.result)).all())
        snapshot = conn.scalar(select(syncs.c.updated_at))
    return {"enabled": enabled(), "checked_at": row.checked_at if row else None,
            "error": row.error if row else None, "counts": counts, "snapshot": snapshot}


def checkpoint(database, now):
    with database.begin() as conn:
        row = conn.execute(select(feed)).first()
        if row is None:
            # Never treat the historical import as a batch of new failures.
            conn.execute(feed.insert().values(id=1, since=now - WINDOW, cursor=2, step=0, pages=1))
            row = conn.execute(select(feed)).one()
    return row


def scan_page(database, clock=time.time):
    position = checkpoint(database, clock())
    # The feed is not time-ordered. Revisit the edges while rotating through
    # every middle page. All consumers use the same sandbox request pacing.
    page = 1 if position.step == 0 else position.pages if position.step == 1 else position.cursor
    with tms.sandbox() as client:
        data = tms.request(client, "GET", "/v1/ndr",
                           params={"status": "open", "page": page, "per_page": PAGE_SIZE}).json()
    now = clock()
    pages = max(1, math.ceil(data["total"] / PAGE_SIZE))
    cursor = position.cursor + int(position.step >= 2)
    if cursor >= pages:
        cursor = 2
    skipped = 0
    with database.begin() as conn:
        for event in data["data"]:
            try:
                attempted = datetime.fromisoformat(event["attempted_at"])
                if attempted.tzinfo is None:
                    raise ValueError("Missing time zone")
                at = attempted.timestamp()
                if at < position.since or at > now or event.get("status", "open") != "open":
                    continue
                case = public_fields(event)
                if (not all(isinstance(case[key], str) and case[key].strip()
                            for key in ("ndr_id", "awb", "brand", "reason", "payment"))
                        or not isinstance(case["attempt"], int)
                        or not isinstance(case["language"], (str, type(None)))):
                    raise ValueError("Incomplete report")
            except (AttributeError, KeyError, TypeError, ValueError):
                skipped += 1
                continue
            ndr = case["ndr_id"]
            if conn.scalar(select(outreach.c.ndr_id).where(outreach.c.ndr_id == ndr)):
                continue
            if conn.scalar(select(chats.c.ndr_id).where(chats.c.ndr_id == ndr)):
                continue
            if not conn.scalar(select(cases.c.ndr_id).where(cases.c.ndr_id == ndr)):
                conn.execute(cases.insert().values(**case))
            remember_reports(conn, ndr)
            late = now > at + WINDOW
            conn.execute(outreach.insert().values(
                ndr_id=ndr, detected_at=now, deadline=at + WINDOW,
                result="overdue" if late else "queued", retry_at=None if late else now))
        step = (position.step + 1) % (8 if pages > 2 else pages)
        conn.execute(feed.update().where(feed.c.id == 1).values(
            pages=pages, step=step, cursor=cursor, checked_at=now,
            error="Incomplete reports skipped" if skipped else None))
    return page


def dispatch(database, clock=time.time):
    with database.connect() as conn:
        job = conn.execute(select(outreach).where(outreach.c.retry_at <= clock())
                           .order_by(outreach.c.deadline).limit(1)).first()
        if not job:
            return
        case = conn.execute(select(cases).where(cases.c.ndr_id == job.ndr_id)).first()
    state = None
    if not case:
        result = "closed"
    elif clock() > job.deadline:
        result = "overdue"
    else:
        try:
            result, shipment = tms.contact_check(case.awb, job.ndr_id, case.reason)
            if result == "open":
                state = opening_for(case, shipment)
        except followup.CONTACT_ERRORS:
            result = "retry"
        except HTTPException as exc:
            result = "retry" if exc.status_code == 503 else "review"

    # Claim only after I/O. The guarded update, local STOP check, opener and
    # timer are committed together. A concurrent worker cannot publish twice.
    with database.begin() as conn:
        match = outreach.c.ndr_id == job.ndr_id
        if not conn.execute(outreach.update().where(match, outreach.c.retry_at == job.retry_at)
                            .values(retry_at=None)).rowcount:
            return
        now = clock()
        opened = retry = None
        if conn.scalar(select(chats.c.ndr_id).where(chats.c.ndr_id == job.ndr_id)):
            result = "manual"
        elif case and conn.scalar(select(followup.blocked(case.awb))):
            result = "opted_out"
        elif result in {"open", "retry"} and now > job.deadline:
            result = "overdue"
        elif result == "retry":
            retry = min(now + 30, job.deadline + 1)
        elif result == "open":
            active = conn.scalar(select(chats.c.ndr_id).where(
                chats.c.awb == case.awb, chats.c.state["status"].as_string().in_(
                    ["collecting", "confirming", "pending", "human", "escalated", "prepaid_pending"])))
            if active:
                result = "active"
            else:
                followup.arm(state, now)
                state["automatic"] = True
                conn.execute(chats.insert().values(ndr_id=job.ndr_id, awb=case.awb, revision=0,
                                                  state=address.for_storage(state)))
                activity.record_chat(conn, job.ndr_id, state, now=now)
                result, opened = "sent", now
        if result not in ("sent", "manual"):
            activity.record(conn, job.ndr_id, "outreach_" + result, at=now)
        conn.execute(outreach.update().where(match).values(result=result, retry_at=retry, opened_at=opened))


async def worker(database, work, delay):
    while True:
        try:
            await asyncio.to_thread(work, database)
        except IntegrityError:
            # A concurrent insert wins. The next pass reads the committed row.
            pass
        except Exception as exc:
            logging.getLogger(__name__).warning("NDR %s failed (%s)", work.__name__, type(exc).__name__)
            if work is scan_page:
                with database.begin() as conn:
                    conn.execute(feed.update().values(error="Feed unavailable · retrying", step=0))
        await asyncio.sleep(delay)
