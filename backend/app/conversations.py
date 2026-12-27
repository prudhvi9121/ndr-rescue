"""Persist each turn independently of the replaceable operations snapshot."""
import time
from typing import Annotated, Literal

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import activity, address, agent, analytics, auth, followup, payment, refusal, tms
from .agent import ELIGIBLE, OPT_OUT, choices, opening, today_ist, turn
from .db import cases, chats, chat_statuses, engine, history, outreach, queue_status, retire_report
from .replies import say


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/conversations", dependencies=[Depends(no_cache)])


class Revision(BaseModel):
    revision: int = Field(ge=0)


class Message(Revision):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class DeskAction(Revision):
    action: Literal["takeover", "desk_ack", "desk_time", "close"]


class AddressForm(Revision):
    line1: str = Field(max_length=180)
    landmark: str = Field(max_length=100)
    city: str = Field(max_length=100)
    pincode: str = Field(max_length=12)


def view(state, revision):
    hidden = {"action_id", "address_action_id", "encrypted_draft", "address_event", "refusal_ndr", "report_reason"}
    if state["status"] not in ("collecting", "confirming"):
        hidden.add("address")
    return {**{k: v for k, v in state.items() if k not in hidden},
            "queue_status": queue_status(state["status"], state.get("address_verified"), state.get("followup")),
            "revision": revision, "days": choices(today_ist())}


def begin_delivery(state):
    """Finish the address action and require a separate proposal and booking key."""
    state.pop("address", None)
    state.pop("issue", None)
    state.update(flow="reattempt", status="collecting", address_verified=True,
                 address_action_id=state.pop("action_id"), date=None, slot=None)
    say(state, "choose_delivery")


def payment_result(state):
    state.pop("issue", None)
    state["status"] = state["payment_mode"].lower()
    if state["status"] == "prepaid_pending":
        say(state, "link_sent" if state["link_sent"] else "payment_wait")
    else:
        say(state, "prepaid")


def load(ndr_id):
    with engine.connect() as conn:
        row = conn.execute(select(chats).where(chats.c.ndr_id == ndr_id)).first()
        if row and "report_reason" not in row.state:
            # Older chats predate cross-workflow returns. Recover the original report only.
            row.state["report_reason"] = conn.scalar(select(history.c.reason).where(
                history.c.ndr_id == ndr_id, history.c.awb == row.awb))
    if row:
        try:
            address.restore(row.state)
        except InvalidToken:
            raise HTTPException(503, "The address draft key is unavailable") from None
        # Older address-only chats already have a verified update. Resume in memory
        # and persist on the next customer turn without replaying the address write.
        if row.state.get("flow") == "address" and row.state["status"] == "updated":
            begin_delivery(row.state)
    return row


def check_messaging(awb):
    with engine.connect() as conn:
        blocked = conn.scalar(select(chats.c.ndr_id).where(
            chats.c.awb == awb, chats.c.state["status"].as_string() == "opted_out"))
    if blocked:
        raise HTTPException(409, "Messaging stopped for this shipment")


@router.get("")
def statuses():
    with engine.connect() as conn:
        return chat_statuses(conn)


@router.get("/{ndr_id}")
def read_chat(ndr_id: str):
    row = load(ndr_id)
    if not row:
        raise HTTPException(404, "Unknown conversation")
    return view(row.state, row.revision)


def opening_for(case, shipment=None):
    """Manual and automatically detected cases share the same language and routing."""
    if case.reason not in ELIGIBLE | {"ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED"}:
        raise HTTPException(409, "This report is not eligible for chat")
    if case.reason == "CUSTOMER_REFUSED":
        state = refusal.opening(case.language, case.ndr_id)
    elif case.reason == "COD_NOT_READY":
        if case.payment.upper() != "COD":
            raise HTTPException(409, "This shipment is not cash on delivery")
        try:
            amount = tms.payment_offer(case.awb) if shipment is None else tms.cod_amount(shipment)
        except (ValueError, TypeError, AttributeError, httpx.HTTPError):
            raise HTTPException(503, "Could not verify the COD amount") from None
        if not amount:
            raise HTTPException(409, "The TMS has no eligible COD amount for this shipment")
        state = payment.opening(case.language, amount)
    elif case.reason == "ADDRESS_ISSUE":
        try:
            city = tms.address_city(case.awb) if shipment is None else (shipment.get("address") or {}).get("city")
            state = address.opening(case.language, city)
        except (ValueError, TypeError, AttributeError, httpx.HTTPError):
            raise HTTPException(503, "Could not verify an open shipment with the TMS") from None
    else:
        state = opening(case.language)
    state["report_reason"] = case.reason
    return state


@router.post("/{ndr_id}")
def start(ndr_id: str):
    row = load(ndr_id)
    if row:
        return view(row.state, row.revision)
    with engine.connect() as conn:
        case = conn.execute(select(cases).where(cases.c.ndr_id == ndr_id)).first()
        detected = conn.scalar(select(outreach.c.result).where(outreach.c.ndr_id == ndr_id))
    if not case:
        raise HTTPException(404, "Unknown report")
    check_messaging(case.awb)
    shipment = None
    if detected:
        if detected != "overdue":
            raise HTTPException(409, "Automatic outreach is pending or suppressed")
        try:
            status, shipment = tms.contact_check(case.awb, ndr_id, case.reason)
        except followup.CONTACT_ERRORS:
            raise HTTPException(503, "Could not verify contact eligibility") from None
        if status != "open":
            raise HTTPException(409, "Report no longer eligible")
    state = opening_for(case, shipment)
    followup.arm(state, time.time())
    try:
        with engine.begin() as conn:
            conn.execute(chats.insert().values(ndr_id=ndr_id, awb=case.awb, revision=0,
                                              state=address.for_storage(state)))
            activity.record_chat(conn, ndr_id, state, now=state["followup"]["opened_at"])
            if detected:
                conn.execute(outreach.update().where(outreach.c.ndr_id == ndr_id)
                             .values(result="manual", opened_at=state["followup"]["opened_at"]))
    except IntegrityError:
        row = load(ndr_id)
        if not row:
            raise
        return view(row.state, row.revision)
    return view(state, 0)


def save(row, state, revision, guard_contact=False, staff=None):
    # Two tabs may be looking at different offers. Reject stale confirmations.
    with engine.begin() as conn:
        previous = conn.scalar(select(chats.c.state).where(chats.c.ndr_id == row.ndr_id))
        statement = chats.update().where(
            chats.c.ndr_id == row.ndr_id, chats.c.revision == revision
        )
        if guard_contact:
            statement = statement.where(~followup.blocked(row.awb))
        changed = conn.execute(statement.values(state=address.for_storage(state), revision=revision + 1))
        if not changed.rowcount:
            raise HTTPException(409, "Reopen the chat to see the latest proposal")
        activity.record_chat(conn, row.ndr_id, state, previous, staff=staff)
        if state["status"] in {"scheduled", "rto"}:
            retire_report(conn, row.ndr_id)
    return revision + 1


@router.post("/{ndr_id}/desk")
def desk(ndr_id: str, body: DeskAction, user=Depends(auth.current_user)):
    row = load(ndr_id)
    if not row:
        raise HTTPException(404, "Unknown conversation")
    state = row.state
    if row.revision != body.revision:
        raise HTTPException(409, "Conversation changed")
    check_messaging(row.awb)
    if body.action == "takeover" and state["status"] in agent.ACTIVE | {"escalated"}:
        followup.cancel(state)
        state.setdefault("followup", {})["taken_at"] = time.time()
        state["status"] = "human"
    elif state["status"] == "human" and body.action == "close":
        state["status"] = "closed"
        state.pop("address", None)
    elif state["status"] == "human" and body.action in {"desk_ack", "desk_time"}:
        try:
            if tms.contact_status(row.awb, ndr_id) != "open":
                raise HTTPException(409, "Shipment no longer eligible for messages")
        except followup.CONTACT_ERRORS:
            raise HTTPException(503, "Could not verify contact eligibility") from None
        say(state, body.action)
        state["messages"][-1]["sender"] = "desk"
    else:
        raise HTTPException(409, "Action unavailable")
    return view(state, save(row, state, body.revision, guard_contact=True, staff=user["username"]))


def customer_turn(state, text, today, coverage, form=None, infer=agent.infer_local, *, ndr_id):
    """Both dashboard and evaluation sessions use the same dialogue rules."""
    stop = address.is_stop(text) if state.get("flow") == "address" else OPT_OUT.search(text)
    if form is None and state["status"] in agent.ACTIVE | {"kept_cod"} and not stop:
        if agent.ABUSE.search(text):
            state["language"] = agent.language_for(agent.normalized(text), state["language"])
            return agent.close_abuse(state)
        if not state.get("refusal_ndr") and refusal.interrupts(text):
            # A later "yes" must never approve the interrupted proposal.
            state.pop("address", None)
            state.pop("issue", None)
            state.update(flow="refusal", status="collecting", refusal_ndr=ndr_id, date=None, slot=None)
    if state.get("flow") == "address":
        address.turn(state, text, coverage, form)
    elif state.get("refusal_ndr"):
        refusal.turn(state, text, today, infer)
    elif state.get("flow") == "payment":
        payment.turn(state, text)
    else:
        turn(state, text, today, infer)


def finish_action(state):
    if state["status"] == "opted_out":
        state["synced"] = True
    elif state.get("flow") == "address":
        say(state, "updated")
        begin_delivery(state)
    elif state.get("flow") == "payment":
        payment_result(state)
    elif state.get("flow") == "rto":
        state["status"] = "rto"
        say(state, "rto")
    else:
        state["status"] = "scheduled"
        say(state, "scheduled")


def remember_verified(awb, shipment):
    # Reuse the read-back. A missing/malformed timeline does not invalidate
    # a verified action, and evaluation sessions never install this callback.
    try:
        if shipment.get("timeline"):
            analytics.cache_timeline(engine, awb, shipment)
    except (ValueError, TypeError, KeyError, AttributeError):
        return


def process(ndr_id, revision, text=None, form=None, *, retry_conflict=True):
    row = load(ndr_id)
    if not row:
        raise HTTPException(404, "Unknown conversation")
    state = row.state
    is_address = state.get("flow") == "address"
    stop = text and (address.is_stop(text) if is_address else OPT_OUT.search(text))
    if stop:
        revision = row.revision  # STOP applies even when a tab has an older proposal.
    elif (text is not None and revision < row.revision
          and (state.get("followup", {}).get("due_at") or state["status"] in followup.DESK)
          and not any(m["sender"] == "customer" for m in state["messages"])):
        # The first reply can cross a timer tick or takeover. Subsequent stale
        # messages must still be rejected, including duplicate desk replies.
        revision = row.revision
    elif row.revision != revision:
        raise HTTPException(409, "Conversation changed. Reopen it before replying")
    if form is not None and not is_address:
        raise HTTPException(409, "This report is not an address correction")
    if state["status"] != "opted_out" and not stop:
        check_messaging(row.awb)
    if text is not None:
        if state["status"] == "opted_out":
            return view(state, revision)
        awaiting_first_reply = "due_at" in state.get("followup", {})
        followup.cancel(state)
        if not stop and state["status"] in followup.DESK:
            if form is not None:
                raise HTTPException(409, "This case is with the delivery team")
            state["messages"].append({"sender": "customer", "text": agent.masked_reply(agent.normalized(text))})
            return view(state, save(row, state, revision))
        try:
            customer_turn(state, text, today_ist(), tms.coverage, form, ndr_id=ndr_id)
        except ValueError:
            raise HTTPException(409, "Conversation is closed") from None
        try:
            revision = save(row, state, revision)
        except HTTPException as exc:
            # A reminder may have committed during address validation. Re-read
            # once for a first reply or STOP, never replay a confirmation.
            if retry_conflict and exc.status_code == 409 and (stop or awaiting_first_reply):
                return process(ndr_id, revision, text, form, retry_conflict=False)
            raise
    elif state["status"] != "pending" and not (state["status"] == "opted_out" and not state["synced"]):
        raise HTTPException(409, "No pending update")

    # A crash or ambiguous timeout leaves a durable, retryable action.
    if state["status"] in ("pending", "opted_out"):
        if text is None:
            with engine.begin() as conn:
                activity.record(conn, ndr_id, "sync_retry")
        success = tms.sync_action(row.awb, state, on_verified=remember_verified)
        if not success:
            reviews = {"address_changed": "review", "payment_changed": "payment_review",
                       "refusal_changed": "return_review"}
            if state.get("issue") in reviews and state["status"] == "pending":
                state["status"] = "review"
                say(state, reviews[state["issue"]])
                return view(state, save(row, state, revision))
            if state.get("issue") not in ("unserved", "pincode") or state["status"] != "pending":
                with engine.begin() as conn:
                    activity.record(conn, ndr_id, "sync_unverified")
                return view(state, revision)
            state["status"] = "collecting"
            state.pop("action_id")
            say(state, state["issue"])
        else:
            finish_action(state)
        revision = save(row, state, revision)
    return view(state, revision)


@router.post("/{ndr_id}/messages")
def message(ndr_id: str, body: Message):
    return process(ndr_id, body.revision, body.text)


@router.post("/{ndr_id}/retry")
def retry(ndr_id: str, body: Revision):
    return process(ndr_id, body.revision)


@router.post("/{ndr_id}/address")
def edit_address(ndr_id: str, body: AddressForm):
    return process(ndr_id, body.revision, text="", form=body.model_dump(exclude={"revision"}))


@router.post("/{ndr_id}/payment-status")
def check_payment(ndr_id: str, body: Revision):
    row = load(ndr_id)
    if not row:
        raise HTTPException(404, "Unknown conversation")
    state = row.state
    if (row.revision != body.revision or state.get("flow") != "payment" or not state.get("action_id")
            or state["status"] not in ("pending", "review", "prepaid_pending")):
        raise HTTPException(409, "No confirmed payment switch to check")
    check_messaging(row.awb)
    before = (state.get("payment_mode"), state.get("link_sent"))
    if not tms.read_payment(row.awb, state, on_verified=remember_verified):
        with engine.begin() as conn:
            activity.record(conn, ndr_id, "payment_unverified")
        raise HTTPException(503, "Cannot verify the switch with the TMS")
    if before == (state["payment_mode"], state["link_sent"]):
        with engine.begin() as conn:
            activity.record(conn, ndr_id, "payment_unchanged")
        return view(state, row.revision)
    payment_result(state)
    return view(state, save(row, state, row.revision))
