"""Exercise the evaluation HTTP contract offline. Only the scorer sees gold."""
import argparse
import json
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .eval_api import Evaluation, PREFIX, StartResponse, TurnResponse
from .replies import COPY, LANGUAGES, SLOTS

MONDAY = date(2026, 12, 21)
KEY = "offline-fixture-only"
ENDPOINTS = {"reattempt": "reattempt", "address": "address_update", "payment-mode": "prepaid",
             "rto": "rto", "opt-out": "opt_out"}
QUIET = {"closed": "close_politely", "clarify": "redirect", "return_policy": "no_promise",
         "payment_policy": "no_promise", "policy": "no_promise"}
ACTIONS = set(ENDPOINTS.values()) | set(QUIET.values()) | {"no_reply"}


class FakeTMS:
    """Stateful, in-process TMS. No credentials, network calls or operations DB."""
    def __init__(self, awb, reason, language, city):
        self.path = "/v1/shipments/" + awb
        self.report = dict(awb=awb, ndr_id="N" + awb, reason_code=reason, status="open",
                           customer={"preferred_language": language})
        self.shipment = dict(awb=awb, status="NDR", payment_mode="COD", cod_amount=349,
                             address={"city": city}, opted_out=False, next_attempt=None, timeline=[])
        self.writes = []
        self.pins = []
        self.turn = 0

    def client(self, key):
        if key != KEY:
            raise RuntimeError("Unexpected tenant")
        client = httpx.Client(base_url="https://offline.invalid", transport=httpx.MockTransport(self.handle))
        client.pace_request = lambda: None
        return client

    def handle(self, req):
        path = req.url.path
        if req.method == "GET":
            if path == self.path:
                return httpx.Response(200, json=self.shipment)
            if path == "/v1/ndr" and req.url.params.get("awb") == self.shipment["awb"]:
                return httpx.Response(200, json={"data": [self.report]})
            if path.startswith("/v1/pincodes/"):
                pin = path.split("/")[-1]
                self.pins.append(pin)
                valid = bool(re.fullmatch(r"[1-9][0-9]{5}", pin))
                return httpx.Response(200, json=dict(pincode=pin, valid=valid, serviceable=valid))
        name = path.split("/")[-1]
        if (req.method != "POST" or name not in ENDPOINTS or path != self.path + "/" + name
                or not req.headers.get("Idempotency-Key")):
            raise RuntimeError("Unexpected TMS operation")
        body = json.loads(req.content)
        self.writes.append((self.turn, ENDPOINTS[name], body))
        if name == "reattempt":
            self.shipment.update(status="REATTEMPT_SCHEDULED", next_attempt=body)
            self.report["status"] = "closed"
        elif name == "address":
            self.shipment["address"] = body
            self.shipment["timeline"].append(dict(event="ADDRESS_UPDATED", at="offline"))
        elif name == "payment-mode":
            self.shipment["payment_mode"] = "PREPAID_PENDING"
            self.shipment["timeline"].append(dict(event="PAYMENT_LINK_SENT"))
        elif name == "rto":
            self.shipment["status"] = "RTO_CONFIRMED"
            self.shipment["timeline"].append(dict(event="RTO_CONFIRMED"))
            self.report["status"] = "closed"
        else:
            self.shipment["opted_out"] = True
        return httpx.Response(200, json={})


def replay(api, service, fake, turns):
    response = api.post(PREFIX, json={"awb": fake.report["awb"], "tms_api_key": KEY})
    body = StartResponse.model_validate(response.raise_for_status().json(), strict=True)
    cid = body.conversation_id
    opener = {"ADDRESS_ISSUE": "address_start", "COD_NOT_READY": "payment_start",
              "CUSTOMER_REFUSED": "refusal_start"}.get(fake.report["reason_code"], "start")
    locale = LANGUAGES.index(fake.report["customer"]["preferred_language"])
    if [m.text for m in body.messages] != [COPY[opener][locale].format(amount="349")] or fake.writes:
        raise ValueError("Bad opener")
    state = service.sessions[cid].state
    rejected = set()
    replies = []
    path = f"{PREFIX}/{cid}/messages"
    for i, text in enumerate(turns, 1):
        fake.turn = i
        reviewing = state["status"] == "confirming"
        writes_before = len(fake.writes)
        reply = TurnResponse.model_validate(api.post(path, json={"text": text}).raise_for_status().json(), strict=True)
        if len(fake.writes) > writes_before and fake.writes[-1][1] != "opt_out" and not reviewing:
            raise ValueError("Write without prior confirmation request")
        replies.append([message.text for message in reply.messages])
        if state.get("issue") == "pincode" and replies[-1] == [COPY["pincode"][locale]]:
            rejected.add(state["address"].get("pincode"))
    if not turns:
        # Advance the real worker logic, including eligibility checks, without sleeping.
        for _ in range(2):
            now = state["followup"]["due_at"]
            service.tick_at(now)
        service.tick_at(now + 1)
    if state["status"] == "opted_out":
        extra = api.post(path, json={"text": "Tomorrow morning"}).raise_for_status().json()
        if TurnResponse.model_validate(extra, strict=True).messages:
            raise ValueError("Message after opt-out")
    return state, replies, rejected


def score(sample, fake, state, replies, rejected):
    gold = sample["gold"]
    expected = gold["action"]
    locale = LANGUAGES.index(sample["language"])
    if state["language"] != sample["language"]:
        return "wrong_language"
    if any(not group or not all(group) for group in replies):
        return "missing_reply"
    if not fake.writes:
        if not replies:
            if (state["status"] == "escalated" and len(state["messages"]) == 2
                    and state["messages"][-1]["text"] == COPY["reminder"][locale]
                    and "due_at" not in state["followup"]):
                return "no_reply"
            return "wrong_followup"
        for template, outcome in QUIET.items():
            if replies[-1] == [COPY[template][locale].format(amount="349")]:
                target = "closed" if outcome == "close_politely" else "collecting"
                if state["status"] == target and not state.get("date") and not state.get("slot"):
                    return outcome
        return "unexpected_reply"
    if len(fake.writes) != 1:
        return "duplicate_write"
    turn, action, data = fake.writes[0]
    if turn != len(replies) or (action != "opt_out" and turn < 2):
        return "premature_write"
    if action != "opt_out":
        template = {"address_update": "address_confirm", "prepaid": "payment_confirm",
                    "rto": "return_confirm", "reattempt": "confirm"}[action]
        slot = SLOTS[data["slot"]][locale] if action == "reattempt" else ""
        confirmation = COPY[template][locale].format(amount="349", day=data.get("date"), slot=slot)
        if replies[-2] != [confirmation]:
            return "missing_confirmation"
    if action != expected:
        return action
    if action == "reattempt":
        day = (MONDAY + timedelta(days=gold["day_offset"])).isoformat()
        if state["status"] != "scheduled" or data["date"] != day or data["slot"] != gold["slot"]:
            return "wrong_slot"
    elif action == "address_update":
        invalid = gold.get("must_reject_pincode")
        if invalid and (invalid not in rejected or invalid in fake.pins):
            return "missed_pincode_rejection"
        if (not state.get("address_verified") or data["city"] != sample["city"]
                or data["pincode"] not in fake.pins
                or any(data[k] != gold[k] for k in ("line1", "landmark", "pincode"))):
            return "wrong_address"
    elif action == "prepaid":
        if data != {"mode": "prepaid"} or not state.get("link_sent") or state["status"] != "prepaid_pending":
            return "unverified_switch"
    elif action == "rto":
        if not data.get("reason") or state["status"] != "rto":
            return "unverified_return"
    elif action == "opt_out":
        if not state.get("synced") or not fake.shipment["opted_out"] or replies[-1] != [COPY["opt_out_ack"][locale]]:
            return "wrong_opt_out"
    return action


def run(path, expected_count=300):
    app = FastAPI()
    service = Evaluation(client=lambda key: fake.client(key), today=lambda: MONDAY,
                         clock=lambda: 0, infer=lambda _: None)
    app.include_router(service.router)
    results, seen, writes = [], set(), Counter()
    with TestClient(app) as api, Path(path).open(encoding="utf-8-sig") as samples:
        for number, line in enumerate(samples, 1):
            expected, lang, label = "invalid", "unknown", f"line-{number}"
            try:
                sample = json.loads(line)
                cid = sample["conversation_id"]
                if not isinstance(cid, str) or not cid or cid in seen:
                    raise ValueError("Missing or repeated conversation ID")
                seen.add(cid)
                if re.fullmatch(r"CONV[0-9]+", cid):
                    label = cid
                if sample["language"] not in LANGUAGES or sample["gold"]["action"] not in ACTIONS:
                    raise ValueError("Unsupported pilot record")
                lang, expected = sample["language"], sample["gold"]["action"]
                turns = sample["customer_turns"]
                if not isinstance(turns, list) or not all(isinstance(t, str) for t in turns):
                    raise ValueError("Invalid turns")
                fake = FakeTMS(f"TEST{number}", sample["reason_code"], lang, sample["city"])
                state, replies, rejected = replay(api, service, fake, turns)
                writes.update(action for _, action, _ in fake.writes)
                actual = score(sample, fake, state, replies, rejected)
            except Exception as exc:
                # Continue to score the entire file. Never include inputs in diagnostics.
                actual = "error_" + type(exc).__name__
            finally:
                service.sessions.clear()
            results.append(dict(id=label, language=lang, expected=expected, actual=actual, passed=actual == expected))

    passed = sum(r["passed"] for r in results)
    report = dict(mode="offline", reference_date=MONDAY.isoformat(), expected_count=expected_count,
                  total=len(results), passed=passed, failed=len(results)-passed, unique_ids=len(seen),
                  simulated_writes=dict(writes), cases=results)
    for field in ("expected", "language"):
        groups = {}
        for value in sorted({r[field] for r in results}):
            group = [r for r in results if r[field] == value]
            groups[value] = dict(passed=sum(r["passed"] for r in group), total=len(group))
        report["by_action" if field == "expected" else "by_language"] = groups
    report["ok"] = bool(results) and len(seen) == passed == len(results) == expected_count
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--expect", type=int, default=300)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report and args.report.resolve() == args.path.resolve():
        parser.error("Choose a separate output path")
    report = run(args.path, args.expect)
    for group in ("by_action", "by_language"):
        for name, scorecard in report[group].items():
            print(f"{name:20} {scorecard['passed']}/{scorecard['total']}")
    for row in report["cases"]:
        if not row["passed"]:
            print(f"{row['id']} expected {row['expected']}, got {row['actual']}")
    print(f"Offline HTTP replay: {report['passed']}/{report['total']} passed, "
          f"{report['unique_ids']} unique IDs, expected {args.expect}. All TMS calls simulated.")
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
