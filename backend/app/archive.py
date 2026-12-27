"""Staff transcript browser independent of the replaceable open-delivery queue."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select

from . import activity, agent
from .conversations import no_cache
from .db import cases, chats, engine, history, queue_status

router = APIRouter(prefix="/api/history/conversations", dependencies=[Depends(no_cache)])


def index_query():
    # Start with chats, including older records that predate the report archive.
    state = chats.c.state
    return select(
        chats.c.ndr_id, chats.c.awb, history.c.brand, history.c.reason, history.c.attempt,
        history.c.attempted_at, state["language"].as_string().label("language"),
        state["status"].as_string().label("status"), state["followup"].label("timer"),
        state["address_verified"].as_boolean().label("verified"),
        cases.c.ndr_id.is_not(None).label("in_queue"),
    ).select_from(chats.outerjoin(history, chats.c.ndr_id == history.c.ndr_id)
                  .outerjoin(cases, chats.c.ndr_id == cases.c.ndr_id))


def summary(row):
    return dict(ndr_id=row.ndr_id, awb=row.awb, brand=row.brand, reason=row.reason,
                attempt=row.attempt, attempted_at=row.attempted_at, language=row.language,
                in_queue=row.in_queue, chat_status=queue_status(row.status, row.verified, row.timer))


@router.get("")
def list_chats(q: str = Query("", max_length=120), scope: Literal["all", "queue", "archived"] = "all",
               offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    query = index_query()
    if q.strip():
        query = query.where(or_(*(column.icontains(q.strip(), autoescape=True)
                                  for column in (chats.c.awb, chats.c.ndr_id, history.c.brand))))
    if scope != "all":
        query = query.where(cases.c.ndr_id.is_(None) if scope == "archived" else cases.c.ndr_id.is_not(None))
    with engine.connect() as conn:
        total = conn.scalar(select(func.count()).select_from(query.subquery()))
        rows = conn.execute(query.order_by(history.c.attempted_at.desc().nulls_last(), chats.c.ndr_id)
                            .offset(offset).limit(limit))
        return {"total": total, "items": [summary(row) for row in rows]}


@router.get("/{ndr_id}")
def transcript(ndr_id: str):
    # Never restore address drafts or run the chat-start / retry / follow-up paths.
    with engine.connect() as conn:
        row = conn.execute(index_query().add_columns(chats.c.state["messages"].label("messages"))
                           .where(chats.c.ndr_id == ndr_id)).first()
        if not row:
            raise HTTPException(404, "No saved conversation for this report.")
        events = activity.events.c
        stamps = {e.message_index: e for e in conn.execute(select(events.message_index, events.at, events.staff)
                  .where(events.ndr_id == ndr_id, events.message_index.is_not(None)))}
    messages = []
    timer = row.timer or {}
    for i, message in enumerate(row.messages):
        sender, text = message["sender"], message["text"]
        # Current customer turns are masked on write. Also protect older free-text turns.
        if sender == "customer" and activity.customer_kind(message) == "reply" and text not in {
                "Edit", "Details hidden", "Reply hidden", "Clarification needed"}:
            text = agent.masked_reply(text.casefold())
        stamp = stamps.get(i)
        at = stamp.at if stamp else None
        if not stamp and i == 0:
            at = timer.get("opened_at")
        elif not stamp and i == 1 and sender == "agent":
            at = timer.get("reminded_at")
        messages.append(dict(sender=sender, text=text, at=at, staff=stamp.staff if stamp else None))
    return {**summary(row), "messages": messages}
