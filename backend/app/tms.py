"""Sandbox writes. Persist the key before the first request and verify the result."""
import os
import time
from hashlib import sha256
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .address import FIELDS, PIN, missing
from .agent import choices, today_ist
from .db import engine, pace
from .refusal import REASONS

TMS = "https://d2fx6o52qv8n2b.cloudfront.net"


def wait_for_request(bucket=1):
    # The API and the standalone importer share one database and sandbox key.
    while True:
        with engine.begin() as conn:
            now = time.time()
            if conn.execute(update(pace).where(pace.c.id == bucket, pace.c.next_request <= now)
                            .values(next_request=now + 2.1)).rowcount:
                return
            until = conn.scalar(select(pace.c.next_request).where(pace.c.id == bucket))
        if until is None:
            try:
                with engine.begin() as conn:
                    conn.execute(pace.insert().values(id=bucket, next_request=now + 2.1))
                return
            except IntegrityError:
                continue
        time.sleep(max(0, until - time.time()))


def request(client, method, path, **kwargs):
    for attempt in range(3):
        getattr(client, "pace_request", wait_for_request)()
        try:
            response = client.request(method, path, **kwargs)
        except httpx.TransportError:
            if attempt == 2:
                raise
            continue
        if response.status_code != 429 and not response.is_server_error:
            response.raise_for_status()
            return response
        if attempt == 2:
            response.raise_for_status()
        retry = response.headers.get("Retry-After", "")
        seconds = int(retry) if retry.isdigit() else 0
        if seconds > 15:
            response.raise_for_status()
        time.sleep(max(seconds, 2 ** attempt))


def sandbox(key=None):
    default = os.getenv("TMS_API_KEY")
    key = default if key is None else key
    if not key:
        raise ValueError("TMS key is missing")
    client = httpx.Client(base_url=TMS, headers={"Authorization": f"Bearer {key}"}, timeout=10)
    if key != default:
        # The configured tenant keeps bucket 1, even through the evaluation API.
        bucket = 2 + int.from_bytes(sha256(key.encode()).digest()[:7], "big")
        client.pace_request = lambda: wait_for_request(bucket)
    return client


def contact_check(awb, ndr_id, reason=None):
    """Check current eligibility and reuse the verified shipment for the opener."""
    with sandbox() as client:
        shipment = request(client, "GET", f"/v1/shipments/{awb}").json()
        if shipment["awb"] != awb or not isinstance(shipment["opted_out"], bool):
            raise ValueError("Unverified contact")
        if shipment["opted_out"]:
            return "opted_out", None
        if shipment["status"] != "NDR" or shipment.get("next_attempt") is not None:
            return "closed", None
        reports = request(client, "GET", "/v1/ndr", params={"awb": awb}).json()["data"]
        for row in reports:
            if row["awb"] == awb and row["ndr_id"] == ndr_id:
                if row["status"] == "open" and (reason is None or row["reason_code"] == reason):
                    return "open", shipment
                return "closed", None
        return "closed", None


def contact_status(awb, ndr_id):
    return contact_check(awb, ndr_id)[0]


def address_city(awb):
    with sandbox() as client:
        shipment = request(client, "GET", f"/v1/shipments/{awb}").json()
    if shipment.get("status") != "NDR" or shipment.get("opted_out") or shipment.get("awb") != awb:
        raise ValueError("Shipment is not eligible")
    return (shipment.get("address") or {}).get("city")


def amount_text(shipment):
    try:
        value = Decimal(str(shipment.get("cod_amount")))
        if not value.is_finite() or value <= 0 or value != value.quantize(Decimal("0.01")):
            return None
    except InvalidOperation:
        return None
    return format(value, ".0f" if value == value.to_integral_value() else ".2f")


def cod_amount(shipment):
    """Use the live amount for both the offer and the final consent check."""
    if (shipment.get("status") != "NDR" or shipment.get("opted_out") is not False
            or str(shipment.get("payment_mode")).upper() != "COD"):
        return None
    return amount_text(shipment)


def payment_offer(awb):
    with sandbox() as client:
        shipment = request(client, "GET", f"/v1/shipments/{awb}").json()
    if shipment.get("awb") != awb:
        raise ValueError("Shipment mismatch")
    return cod_amount(shipment)


def has_link(result):
    # The TMS delivers the link. Never log, persist or return the URL.
    return isinstance(result, dict) and any(
        isinstance(result.get(field), str) and result[field].startswith("https://")
        for field in ("payment_link", "payment_url"))


def check_pin(client, pin):
    if not PIN.fullmatch(pin):
        return "pincode"
    data = request(client, "GET", f"/v1/pincodes/{pin}").json()
    if not isinstance(data, dict) or str(data.get("pincode")) != pin:
        return "unavailable"
    if data.get("valid") is False:
        return "pincode"
    if data.get("valid") is not True or not isinstance(data.get("serviceable"), bool):
        return "unavailable"
    return None if data["serviceable"] else "unserved"


def coverage(pin):
    try:
        with sandbox() as client:
            return check_pin(client, pin)
    except (httpx.HTTPError, ValueError, TypeError):
        return "unavailable"


def last_address_event(shipment):
    return max((event["at"] for event in shipment.get("timeline", [])
                if event.get("event") == "ADDRESS_UPDATED" and event.get("at")), default=None)


def same_shipment(awb, shipment, state):
    if shipment.get("awb") != awb:
        return False
    if state["status"] == "opted_out":
        return True
    if shipment.get("opted_out"):
        return False
    if state.get("address_event") and last_address_event(shipment) != state["address_event"]:
        state["issue"] = "address_changed"
        return False
    return True


def verified(shipment, state):
    if state["status"] == "opted_out":
        return shipment.get("opted_out") is True
    if state.get("flow") == "rto":
        return (shipment.get("status") == "RTO_CONFIRMED"
                and shipment.get("next_attempt") is None
                and any(event.get("event") == "RTO_CONFIRMED"
                        for event in shipment.get("timeline", [])))
    if state.get("flow") == "payment":
        mode = str(shipment.get("payment_mode")).upper()
        if mode not in ("PREPAID_PENDING", "PREPAID"):
            return False
        if mode == "PREPAID_PENDING" and amount_text(shipment) != state["amount"]:
            return False
        state["payment_mode"] = mode
        state["link_generated"] = has_link(shipment) or bool(state.get("link_generated"))
        state["link_sent"] = any(event.get("event") == "PAYMENT_LINK_SENT"
                                 for event in shipment.get("timeline", []))
        return True
    if state.get("flow") == "address":
        actual = shipment.get("address") or {}
        matches = all(str(actual.get(k, "")).strip().casefold() == state["address"][k].casefold()
                      for k in FIELDS)
        if matches:
            # Keep a timeline reference instead of the verified address itself.
            state["address_event"] = last_address_event(shipment)
        return matches
    next_attempt = shipment.get("next_attempt")
    return isinstance(next_attempt, dict) and all(
        next_attempt.get(field) == state[field] for field in ("date", "slot"))


def apply_action(client, awb, state, *, today=None, on_verified=None):
    def confirmed(shipment):
        if not verified(shipment, state):
            return False
        if on_verified:
            on_verified(awb, shipment)
        return True

    path = f"/v1/shipments/{awb}"
    current = request(client, "GET", path).json()
    if not same_shipment(awb, current, state):
        return False
    if state.get("flow") == "address" and state["status"] != "opted_out":
        if missing(state["address"]):
            return False
    if confirmed(current):
        return True
    if state["status"] == "opted_out":
        endpoint, data = "opt-out", {}
    elif state.get("flow") == "rto":
        # Keep a lagging timeline retryable without repeating the return.
        if current.get("status") == "RTO_CONFIRMED" and current.get("next_attempt") is None:
            return False
        if (state["status"] != "pending" or state.get("return_reason") not in REASONS
                or current.get("status") != "NDR" or current.get("next_attempt") is not None
                or current.get("opted_out") is not False):
            state["issue"] = "refusal_changed"
            return False
        # A local snapshot can outlive a delivery attempt. Check the returned row,
        # since the sandbox may ignore the status filter on an AWB lookup.
        reports = request(client, "GET", "/v1/ndr", params={"awb": awb}).json()["data"]
        reason = state.get("report_reason", "CUSTOMER_REFUSED")
        if not reason or not any(
            row["awb"] == awb and row["ndr_id"] == state["refusal_ndr"]
            and row["status"] == "open" and row["reason_code"] == reason
            for row in reports
        ):
            state["issue"] = "refusal_changed"
            return False
        endpoint, data = "rto", {"reason": REASONS[state["return_reason"]]}
    elif state.get("flow") == "payment":
        # Only COD may reach this write. PREPAID_PENDING was reconciled above.
        if state["status"] != "pending" or not state.get("amount") or cod_amount(current) != state["amount"]:
            state["issue"] = "payment_changed"
            return False
        endpoint, data = "payment-mode", {"mode": "prepaid"}
    elif state.get("flow") == "address":
        if current.get("status") != "NDR":
            return False
        endpoint, data = "address", state["address"]
        issue = check_pin(client, data["pincode"])
        if issue:
            if issue in ("unserved", "pincode"):
                state["issue"] = issue
            return False
    else:
        if (current.get("status") != "NDR" or current.get("next_attempt")
                or state["date"] not in choices(today or today_ist())):
            return False
        endpoint = "reattempt"
        data = {"date": state["date"], "slot": state["slot"], "note": "Confirmed in customer chat"}
    response = request(client, "POST", f"{path}/{endpoint}", json=data,
                       headers={"Idempotency-Key": state["action_id"]})
    if endpoint == "payment-mode":
        try:
            state["link_generated"] = has_link(response.json())
        except ValueError:
            state["link_generated"] = False
    result = request(client, "GET", path).json()
    return same_shipment(awb, result, state) and confirmed(result)


def sync_action(awb, state, *, on_verified=None):
    try:
        with sandbox() as client:
            return apply_action(client, awb, state, on_verified=on_verified)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
        return False


def read_payment(awb, state, *, on_verified=None):
    """Reconcile the payment mode with GET only. Never issue a link here."""
    try:
        with sandbox() as client:
            shipment = request(client, "GET", f"/v1/shipments/{awb}").json()
        if not same_shipment(awb, shipment, state) or not verified(shipment, state):
            return False
        if on_verified:
            on_verified(awb, shipment)
        return True
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return False
