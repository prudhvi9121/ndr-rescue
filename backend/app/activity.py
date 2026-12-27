"""Append operational events in the same transaction as their originating change."""
import time
from datetime import date

from sqlalchemy import Column, Float, Integer, String, Table

from .db import metadata


events = Table(
    "shipment_activity", metadata,
    Column("id", Integer, primary_key=True),
    Column("ndr_id", String, nullable=False, index=True),
    Column("at", Float, nullable=False),
    Column("source", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("message_index", Integer),
    Column("staff", String),
    Column("slot", String),
)


def record(conn, ndr_id, kind, *, at=None, source="system", index=None, staff=None, slot=None):
    # Never copy a chat body, draft, payment link, action key or TMS detail into this table.
    conn.execute(events.insert().values(ndr_id=ndr_id, at=at if at is not None else time.time(),
                 source=source, kind=kind, message_index=index, staff=staff, slot=slot))


def delivery_slot(state):
    if state.get("slot") in ("morning", "afternoon", "evening") and state.get("date"):
        return f"{date.fromisoformat(state['date']).isoformat()} · {state['slot']}"


def customer_kind(message):
    # Only known, already masked labels may classify older customer turns.
    return {"STOP": "stop", "Confirmed": "confirmed_address", "Address details hidden": "address_details",
            "Return confirmed": "confirmed_rto", "Prepaid switch confirmed": "confirmed_payment",
            "Pricing question": "pricing_question", "Keep COD": "keep_cod",
            "Online payment requested": "payment_requested", "Return requested": "return_requested",
            "Order disputed": "order_disputed", "Keep order": "keep_order_requested",
            "Abusive reply hidden": "abuse"}.get(message["text"], "reply")


def record_chat(conn, ndr_id, state, previous=None, *, staff=None, now=None):
    """Record each committed message once, plus transitions without a message."""
    previous = previous or {}
    start = len(previous.get("messages", []))
    status = state["status"]
    timer = state.get("followup", {})
    at = now if now is not None else time.time()
    for index, message in enumerate(state["messages"][start:], start):
        sender = message["sender"]
        kind = message.get("template", "reply")
        slot = None
        if index == 0:
            kind = "automatic_greeting" if state.get("automatic") else "greeting"
        elif sender == "customer":
            kind = customer_kind(message)
            if status == "opted_out":
                kind = "stop"
            elif status == "pending":
                flow = state.get("flow", "reattempt")
                kind = "confirmed_" + flow
                if flow == "reattempt":
                    slot = delivery_slot(state)
        elif kind == "address_confirm":
            record(conn, ndr_id, "coverage_verified", at=at)
        elif kind in ("confirm", "scheduled"):
            slot = delivery_slot(state)
        record(conn, ndr_id, kind, at=at, source=sender, index=index, slot=slot,
               staff=staff if sender == "desk" else None)

    if status != previous.get("status"):
        if status == "human":
            record(conn, ndr_id, "takeover", at=timer["taken_at"], source="desk", staff=staff)
        elif status == "escalated":
            record(conn, ndr_id, "escalated", at=timer["escalated_at"])
        elif status == "closed" and start == len(state["messages"]):
            record(conn, ndr_id, "closed", at=at, source="desk" if staff else "system", staff=staff)
        elif status == "pending":
            record(conn, ndr_id, "sync_pending", at=at)
    if status == "opted_out" and state.get("synced") and not previous.get("synced"):
        record(conn, ndr_id, "opt_out_verified", at=at)
