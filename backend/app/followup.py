"""One durable timer per newly opened chat. Times are UTC epoch seconds."""
import asyncio
import logging
import os
import time

import httpx
from sqlalchemy import select

from . import activity, tms
from .db import chats
from .replies import say

CONTACT_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError)
DESK = {"escalated", "human"}


def arm(state, now):
    first = int(os.getenv("REMINDER_AFTER_SECONDS") or 1800)
    second = int(os.getenv("ESCALATE_AFTER_SECONDS") or 1800)
    if min(first, second) < 1:
        raise ValueError("Follow-up delays must be positive")
    state["followup"] = {"opened_at": now, "due_at": now + first, "wait_seconds": second}


def cancel(state):
    state.get("followup", {}).pop("due_at", None)


def advance(state, now):
    timer = state.get("followup", {})
    if (state["status"] != "collecting" or timer.get("due_at", float("inf")) > now
            or any(m["sender"] == "customer" for m in state["messages"])):
        return False
    if "reminded_at" in timer:
        cancel(state)
        timer["escalated_at"] = now
        state["status"] = "escalated"
    else:
        say(state, "reminder")
        timer.update(reminded_at=now, due_at=now + timer["wait_seconds"])
    return True


def blocked(awb):
    other = chats.alias()
    return select(other.c.ndr_id).where(
        other.c.awb == awb, other.c.state["status"].as_string() == "opted_out").exists()


def run_due(database, clock=time.time):
    # Read only due chats. No database transaction stays open during TMS calls.
    due = chats.c.state["followup"]["due_at"].as_float()
    with database.connect() as conn:
        rows = conn.execute(select(chats, blocked(chats.c.awb).label("blocked"))
                            .where(due <= clock()).order_by(due).limit(10)).all()
    for row in rows:
        state = row.state
        previous = {**state, "messages": list(state["messages"])}
        deferred = False
        try:
            status = "closed" if row.blocked else tms.contact_status(row.awb, row.ndr_id)
        except CONTACT_ERRORS:
            # A temporary outage is neither permission to message nor a refusal.
            state["followup"]["due_at"] = clock() + 60
            deferred = True
        else:
            if status == "open":
                if not advance(state, clock()):
                    continue
            else:
                cancel(state)
                state["status"] = status
                if status == "opted_out":
                    state["synced"] = True
        # Only the first worker to match this revision can publish. Re-check
        # STOP on other reports for this AWB after the network round trip.
        statement = chats.update().where(chats.c.ndr_id == row.ndr_id,
                                         chats.c.revision == row.revision)
        if not row.blocked:
            statement = statement.where(~blocked(row.awb))
        with database.begin() as conn:
            if conn.execute(statement.values(state=state, revision=row.revision + 1)).rowcount:
                if deferred:
                    activity.record(conn, row.ndr_id, "followup_deferred", at=clock())
                else:
                    activity.record_chat(conn, row.ndr_id, state, previous, now=clock())


async def worker(database):
    while True:
        try:
            await asyncio.to_thread(run_due, database)
        except Exception as exc:
            logging.getLogger(__name__).error("Follow-up check failed (%s)", type(exc).__name__)
        await asyncio.sleep(2)
