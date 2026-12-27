"""Local address collection. Raw customer text never enters the chat log or AI."""
import json
import os
import re
from uuid import uuid4

from cryptography.fernet import Fernet

from .agent import ACTIVE, NO, OPT_OUT, confirmed, language_for, normalized
from .db import ROOT
from .replies import LANGUAGES, say

FIELDS = ("line1", "landmark", "city", "pincode")
PIN = re.compile(r"[1-9][0-9]{5}")
HOUSE = re.compile(r"^(?:(?:flat|house|plot|door|unit|apt|apartment|villa|shop|building|block|घर|मकान|வீடு)"
                   r"\s*(?:no\.?|number|नंबर|எண்)?\s*)?#?\s*(?:[a-z]{1,3}[- /]?)?[0-9]+", re.I)
PRIVATE = re.compile(r"(?:\d[\s().+-]*){9,}|@|https?://")
KEY_PATH = ROOT / ".address.key"


def cipher():
    key = os.getenv("ADDRESS_KEY")
    if key:
        return Fernet(key.encode())
    if not KEY_PATH.exists():
        try:
            with KEY_PATH.open("xb") as f:
                f.write(Fernet.generate_key())
        except FileExistsError:
            pass
    return Fernet(KEY_PATH.read_bytes())


def for_storage(state):
    if "address" not in state:
        return state
    data = state.copy()
    raw = json.dumps(data.pop("address")).encode()
    data["encrypted_draft"] = cipher().encrypt(raw).decode()
    return data


def restore(state):
    if "encrypted_draft" in state:
        token = state.pop("encrypted_draft")
        state["address"] = json.loads(cipher().decrypt(token.encode()))


def opening(language, city):
    state = {"flow": "address", "status": "collecting", "language": language if language in LANGUAGES else "en",
             "messages": [], "address": {"city": city or ""}}
    say(state, "address_start")
    return state


def missing(fields):
    line = fields.get("line1", "")
    number = HOUSE.match(line)
    if not number or not any(c.isalpha() for c in line[number.end():]) or len(line) > 180:
        return "line1"
    for field in ("landmark", "city"):
        value = fields.get(field, "")
        if not 2 <= len(value) <= 100 or not any(c.isalpha() for c in value):
            return field
    if not PIN.fullmatch(fields.get("pincode", "")):
        return "pincode"
    return None


def parse(raw, previous):
    """Read comma-separated components, including corrections to a single field."""
    text = re.sub(r"^.*?(?:full address:|it is |गलत है।|தவறு\.|galat hai\.|missing tha\.)\s*", "", raw, flags=re.I)
    chunks = [s.strip(" .।") for s in re.split(r"[,;\n]", text) if s.strip()]
    fields, line = {}, []
    for chunk in chunks:
        pin = re.search(r"(?:\b(?:pin(?:\s*code)?|पिनकोड|பின்கோடு)\s*[:\-]?\s*|^)([0-9]{4,8})(?:\s+(?:hai|है))?$", chunk, re.I)
        if not pin:
            pin = re.search(r"\s([0-9]{5,7})$", chunk)
        if pin:
            fields["pincode"] = pin[1]
            chunk = chunk[:pin.start()].strip()
            if not chunk or chunk.lower() in {"sorry", "sorry it is"}:
                continue
        landmark = re.match(r"^(?:near|landmark|nearby)\s*[:\-]?\s+(.+)$", chunk, re.I)
        nearby = re.match(r"^(.+?)\s+(?:ke paas|के पास|அருகில்)$", chunk, re.I)
        city = re.match(r"^(?:city|शहर|நகரம்)\s*[:\-]?\s+(.+)$", chunk, re.I)
        if landmark or nearby:
            fields["landmark"] = (landmark or nearby)[1].strip()
        elif city:
            fields["city"] = city[1].strip()
        elif "landmark" in fields:
            fields["city"] = chunk
        elif line or HOUSE.match(chunk):
            line.append(chunk)
        elif len(chunks) == 1 and missing(previous) in ("city", "landmark"):
            fields[missing(previous)] = chunk
    if line:
        fields["line1"] = ", ".join(line)
    return fields


def is_stop(text):
    # A common landmark is "near the bus stop".
    return OPT_OUT.search(re.sub(r"\bbus\s+stop\b", "", text, flags=re.I))


def turn(state, text, coverage, form=None):
    if is_stop(text):
        state.pop("address", None)
        state.update(status="opted_out", action_id=str(uuid4()), synced=False)
        state["messages"].append({"sender": "customer", "text": "STOP"})
        return
    if state["status"] not in ACTIVE:
        raise ValueError("Conversation is closed")
    if text:
        lang = language_for(text.casefold(), state["language"])
        if re.search(r"galat|ke paas|ghar|sahi hai", text, re.I):
            lang = "hinglish"
        elif re.search(r"full address|address is wrong", text, re.I):
            lang = "en"
        state["language"] = lang
    accepted = confirmed(text) and form is None
    edit = normalized(text) in NO
    label = "Edit" if edit else "Address details hidden"
    if accepted and state["status"] == "confirming":
        label = "Confirmed"
    state["messages"].append({"sender": "customer", "text": label})
    if accepted and state["status"] == "confirming" and not missing(state["address"]):
        state.update(status="pending", action_id=str(uuid4()))
        return

    state.update(status="collecting", issue=None)
    if edit or accepted or PRIVATE.search(text):
        return say(state, "address_edit")
    changes = form if form is not None else parse(text, state["address"])
    if not changes or any(PRIVATE.search(v) for v in changes.values()):
        return say(state, "address_edit")
    state["address"].update({k: v.strip() for k, v in changes.items() if k in FIELDS})
    issue = missing(state["address"])
    if not issue:
        issue = coverage(state["address"]["pincode"])
    if issue:
        state["issue"] = issue
        return say(state, issue)
    state["status"] = "confirming"
    say(state, "address_confirm")
