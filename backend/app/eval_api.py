"""Opt-in test hooks. Evaluation credentials and chats never enter the queue."""
import asyncio
import time
from dataclasses import dataclass, field
from threading import Lock
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import address, agent, conversations, followup, tms
from .replies import say

PREFIX = "/api/eval/conversations"
TTL = 2 * 60 * 60


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    awb: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    tms_api_key: SecretStr


class Reply(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    text: str = Field(min_length=1, max_length=500)


class AgentMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)


class StartResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(min_length=1)
    messages: list[AgentMessage] = Field(min_length=1)


class TurnResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[AgentMessage]


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def run(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                # FastAPI validation details can include the entire input body.
                raise HTTPException(422, "Invalid evaluation request") from None
            except httpx.HTTPStatusError as exc:
                code = exc.response.status_code
                raise HTTPException(code if code in (401, 403, 404, 409, 429) else 503,
                                    "Sandbox request rejected") from None
            except followup.CONTACT_ERRORS:
                raise HTTPException(503, "Sandbox verification unavailable") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return run


@dataclass
class Session:
    key: SecretStr
    awb: str
    ndr_id: str
    state: dict = field(repr=False)
    expires: float
    lock: Lock = field(default_factory=Lock)


def current_report(client, awb):
    shipment = tms.request(client, "GET", f"/v1/shipments/{awb}").json()
    if (shipment["awb"] != awb or shipment["status"] != "NDR" or shipment["opted_out"] is not False
            or shipment.get("next_attempt") is not None):
        raise HTTPException(409, "Shipment is not eligible")
    reports = tms.request(client, "GET", "/v1/ndr", params={"awb": awb}).json()["data"]
    matches = [r for r in reports if r["awb"] == awb and r["status"] == "open"]
    if not matches:
        raise HTTPException(409, "No open report for this shipment")
    report = max(matches, key=lambda r: (r.get("attempt_no", 0), r.get("attempted_at", "")))
    case = SimpleNamespace(reason=report["reason_code"], ndr_id=report["ndr_id"],
                           language=(report.get("customer") or {}).get("preferred_language"),
                           payment=shipment.get("payment_mode", ""))
    return case, shipment


def agent_messages(state, start=0):
    return [AgentMessage(text=m["text"]) for m in state["messages"][start:] if m["sender"] == "agent"]


class Evaluation:
    """One in-memory session per tenant and active shipment, serialized per chat."""
    def __init__(self, client=tms.sandbox, today=agent.today_ist, clock=time.time, infer=agent.infer_local):
        self.client, self.today, self.clock, self.infer = client, today, clock, infer
        self.sessions = {}
        self.guard = Lock()
        self.router = APIRouter(prefix=PREFIX, route_class=PrivateRoute, tags=["Evaluation"])
        self.router.post("")(self.start)
        self.router.post("/{id}/messages")(self.message)

    def start(self, body: Start) -> StartResponse:
        key = body.tms_api_key.get_secret_value()
        if not key or len(key) > 1024 or not key.isascii() or not key.isprintable() or " " in key:
            raise HTTPException(422, "Invalid sandbox key")
        with self.client(key) as client:
            case, shipment = current_report(client, body.awb)
        state = conversations.opening_for(case, shipment)
        now = self.clock()
        followup.arm(state, now)
        with self.guard:
            for cid, other in self.sessions.items():
                if other.awb == body.awb and other.key == body.tms_api_key and other.expires > now:
                    if other.state["status"] == "opted_out":
                        raise HTTPException(409, "Messaging stopped")
                    if other.ndr_id == case.ndr_id:
                        return StartResponse(conversation_id=cid, messages=agent_messages(other.state))
            if len(self.sessions) >= 2000:
                raise HTTPException(503, "Evaluation session capacity reached")
            cid = str(uuid4())
            self.sessions[cid] = Session(body.tms_api_key, body.awb, case.ndr_id, state, now + TTL)
        return StartResponse(conversation_id=cid, messages=agent_messages(state))

    def message(self, id: str, body: Reply) -> TurnResponse:
        with self.guard:
            session = self.sessions.get(id)
        if not session or session.expires <= self.clock():
            raise HTTPException(404, "Unknown or expired evaluation conversation")
        with session.lock:
            state = session.state
            session.expires = self.clock() + TTL
            start = len(state["messages"])
            stop = address.is_stop(body.text) if state.get("flow") == "address" else agent.OPT_OUT.search(body.text)
            if state["status"] == "opted_out" and state.get("synced"):
                return TurnResponse(messages=[])
            if not stop and state["status"] not in agent.ACTIVE | {"kept_cod", "pending", "opted_out"}:
                return TurnResponse(messages=[])
            with self.client(session.key.get_secret_value()) as client:
                today = self.today()
                if state["status"] not in {"pending", "opted_out"} or (stop and state["status"] == "pending"):
                    followup.cancel(state)
                    conversations.customer_turn(state, body.text, today,
                                                lambda pin: tms.check_pin(client, pin), infer=self.infer,
                                                ndr_id=session.ndr_id)
                # Keep the confirmed proposal and original idempotency key across
                # ambiguous timeouts. A repeat call reconciles before any retry.
                if state["status"] in {"pending", "opted_out"}:
                    if not tms.apply_action(client, session.awb, state, today=today):
                        if state.get("issue") in ("unserved", "pincode"):
                            state["status"] = "collecting"
                            state.pop("action_id", None)
                            say(state, state["issue"])
                        else:
                            raise HTTPException(503, "Action has not been verified")
                    else:
                        conversations.finish_action(state)
                        if state["status"] == "opted_out":
                            # One inline acknowledgement to the evaluator only.
                            say(state, "opt_out_ack")
            return TurnResponse(messages=agent_messages(state, start))

    def tick_at(self, now):
        with self.guard:
            expired = [cid for cid, s in self.sessions.items() if s.expires <= now and not s.lock.locked()]
            for cid in expired:
                del self.sessions[cid]
            due = [s for s in self.sessions.values()
                   if s.state.get("followup", {}).get("due_at", float("inf")) <= now]
        for session in due:
            with session.lock:
                state = session.state
                if "due_at" not in state["followup"]:
                    continue
                try:
                    with self.client(session.key.get_secret_value()) as client:
                        case, _ = current_report(client, session.awb)
                    if case.ndr_id != session.ndr_id:
                        followup.cancel(state)
                        continue
                    followup.advance(state, max(now, self.clock()))
                except HTTPException:
                    followup.cancel(state)
                except followup.CONTACT_ERRORS:
                    state["followup"]["due_at"] = self.clock() + 60

    async def worker(self):
        while True:
            await asyncio.to_thread(self.tick_at, self.clock())
            await asyncio.sleep(2)
