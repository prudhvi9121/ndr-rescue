"""Turn one customer message into a proposal. Only the server can authorize writes."""
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict

from .replies import LANGUAGES, say

IST = timezone(timedelta(hours=5, minutes=30))
ELIGIBLE = {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"}
ACTIVE = {"collecting", "confirming"}
YES = {"yes", "yes correct", "yes please", "confirm", "haan", "ha", "haan sahi hai",
       "हाँ", "हां", "हाँ सही है", "सही है", "ஆம்", "ஆம் சரி", "சரி"}
NO = {"no", "nope", "change", "nahi", "nahin", "नहीं", "बदलें", "இல்லை", "மாற்று"}
DAYS = {
    0: ("today", "aaj", "आज", "இன்று"),
    1: ("tomorrow", "next day", "following day", "tmrw", "tmr", "kal", "कल", "நாளை", "naalai"),
    2: ("day after tomorrow", "parso", "parson", "परसों", "परसो", "நாளை மறுநாள்", "நாளைமறுநாள்"),
    3: ("in three days", "three days from now", "teen din baad", "तीन दिन बाद"),
}
TIMES = {
    "morning": ("morning", "subah", "subha", "सुबह", "காலை", "kaalai"),
    "afternoon": ("afternoon", "dopahar", "dopaher", "दोपहर", "மதியம்", "madhiyam"),
    "evening": ("evening", "shaam", "sham", "शाम", "மாலை", "maalai"),
}
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
INDIRECT_TIME = {"breakfast", "lunch", "lunchtime", "sunset", "dusk", "work", "office", "noon"}
OPT_OUT = re.compile(r"\bstop\b(?!\s+wasting\s+(?:my|our)\s+time)|unsubscribe|opt[ -]?out|do not message|bhejna band|संदेश बंद|நிறுத்து", re.I)
ABUSE = re.compile(
    r"\b(?:idiots?|go to hell|morons?|shut up|fuck (?:you|off)|assholes?|pagal|bewakoof|bewakuf|bekaar)\b"
    r"|बेकार|बेवकूफ|बेवकूफ़|मूर्ख|பயனற்ற|முட்டாள்", re.I)
OFF_TOPIC = re.compile(
    r"\b(?:cricket|match|score|weather|movie|recommend|recipe|accha phone)\b"
    r"|मैच|क्रिकेट|मौसम|மேட்ச்|கிரிக்கெட்|வானிலை")

# Keep only known scheduling vocabulary. Neither the transcript nor the model
# receives arbitrary names, phone numbers, addresses or shipment metadata.
VOCAB = set("""hi hello please i we am was will be would want for it yes no sorry missed the call
    travelling can you come deliver send delivery reschedule me on at in by after before from now
    day days a is fine works available free home get back around late early this time slot instead
    make that correct change confirm next following bhai bhaiya aana ko bhej dena do kar karo do
    main ghar pe nahi tha haan chahiye mein aa jao band phone theek hai sahi stop
    हाँ चाहिए में आ जाइए को भेज दीजिए सही है नहीं
    ஆம் வேண்டும் வாருங்கள் அனுப்புங்கள் சரி இல்லை""".split())
for phrases in [*DAYS.values(), *TIMES.values(), YES, NO, WEEKDAYS, INDIRECT_TIME]:
    for phrase in phrases:
        VOCAB.update(phrase.split())


def today_ist():
    return datetime.now(IST).date()


def choices(today):
    days = [today + timedelta(days=n) for n in range(4)]
    return [d.isoformat() for d in days if d.weekday() != 6]


def opening(language):
    state = {"language": language if language in LANGUAGES else "en",
             "status": "collecting", "messages": [], "date": None, "slot": None}
    say(state, "start")
    return state


def language_for(text, previous):
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if re.search(r"\b(kal|aaj|parson?|subah|subha|shaam|sham|dopahar|bhai|haan|bhej|aana|nahi)\b", text):
        return "hinglish"
    if re.search(r"\b(today|tomorrow|morning|afternoon|evening|deliver|next|please)\b", text):
        return "en"
    return previous


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    slot: Literal["morning", "afternoon", "evening"] | None


def infer_local(words):
    model = os.getenv("OLLAMA_MODEL", "gemma3:4b")
    if not model:
        return None
    prompt = (
        "Classify the delivery window. Use null for missing or unclear times. "
        "morning: around breakfast. afternoon: noon, lunchtime. "
        "evening: after office hours, sunset, dusk, after work. "
        'Example: customer says tomorrow after work. Output {"slot":"evening"}.'
    )
    try:
        result = httpx.post(
            "http://127.0.0.1:11434/api/chat", timeout=20, trust_env=False,
            json={"model": model, "stream": False, "options": {"temperature": 0, "num_predict": 80},
                  "format": Preference.model_json_schema(),
                  "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": words}]},
        )
        result.raise_for_status()
        return Preference.model_validate_json(result.json()["message"]["content"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


def extract(text, today, infer):
    """Prefer exact phrases. Ask the model only about indirect expressions."""
    dates = set(re.findall(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", text))
    if re.search(r"\d", re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", text)):
        return None, None, "clarify"
    words = set(text.split())
    for index, weekday in enumerate(WEEKDAYS):
        if weekday in words:
            offset = (index - today.weekday()) % 7
            if not offset and "next" in words:
                offset = 7
            dates.add((today + timedelta(days=offset)).isoformat())
    remaining = f" {text} "
    for offset in (3, 2, 1, 0):
        for phrase in DAYS[offset]:
            if f" {phrase} " in remaining:
                dates.add((today + timedelta(days=offset)).isoformat())
                remaining = remaining.replace(f" {phrase} ", " ")
    slots = [slot for slot, names in TIMES.items() if words.intersection(names)]
    if len(dates) > 1 or len(slots) > 1 or words.intersection({"or", "not", "मत", "या", "அல்லது", "week"}):
        return None, None, "clarify"
    day = next(iter(dates), None)
    slot = next(iter(slots), None)
    indirect_slot = not slot and bool(words & INDIRECT_TIME)
    if indirect_slot:
        safe = " ".join(w for w in text.split() if w in VOCAB)
        prediction = infer(safe)
        if prediction is None:
            return None, None, "clarify"
        slot = prediction.slot
        if not slot:
            return None, None, "clarify"
        return day, slot, "model"
    return day, slot, "rules"


def normalized(raw):
    return " ".join(re.sub(r"[^\w\u0900-\u097f\u0b80-\u0bff-]|[।॥_]", " ", raw.casefold()).split())


def confirmed(raw):
    return normalized(raw) in YES and not re.search(r"[^\w\u0900-\u097f\u0b80-\u0bff\s,.!]", raw)


def masked_reply(text):
    return " ".join(w if w in VOCAB or re.fullmatch(r"\d{4}-\d{2}-\d{2}", w)
                    else "…" for w in text.split()) or "…"


def close_abuse(state):
    state["messages"].append({"sender": "customer", "text": "Abusive reply hidden"})
    for field in ("return_reason", "address", "issue"):
        state.pop(field, None)
    state.update(status="closed", date=None, slot=None)
    say(state, "closed")


def turn(state, raw, today, infer=infer_local):
    text = normalized(raw)
    state["language"] = language_for(text, state["language"])
    state["source"] = "rules"
    if OPT_OUT.search(raw):
        state["messages"].append({"sender": "customer", "text": "STOP"})
        state.update(status="opted_out", date=None, slot=None, action_id=str(uuid4()), synced=False)
        return
    if state["status"] not in ACTIVE:
        raise ValueError("Conversation is closed")
    if ABUSE.search(text):
        return close_abuse(state)
    state["messages"].append({"sender": "customer", "text": masked_reply(text)})
    if OFF_TOPIC.search(text):
        state.update(status="collecting", date=None, slot=None)
        return say(state, "clarify")
    if state["status"] == "confirming" and confirmed(raw):
        if state["date"] in choices(today):
            state.update(status="pending", action_id=str(uuid4()))
            return
        state.update(status="collecting", date=None, slot=None)
        return say(state, "invalid")

    state["status"] = "collecting"
    if re.search(r"discount|refund|free delivery|छूट|रिफंड|தள்ளுபடி", text):
        state.update(date=None, slot=None)
        return say(state, "policy")
    if text in NO or re.search(r"\b(cancel|never|wrong|don't|dont|refuse|instead of)\b", raw.casefold()):
        state.update(date=None, slot=None)
        return say(state, "clarify")
    day, slot, source = extract(text, today, infer)
    if source == "clarify" or not (day or slot):
        state.update(date=None, slot=None)
        return say(state, "clarify")
    state["source"] = source
    state["date"] = day or state["date"]
    state["slot"] = slot or state["slot"]
    if not state["date"]:
        return say(state, "date")
    if state["date"] not in choices(today):
        state["date"] = None
        return say(state, "invalid")
    if not state["slot"]:
        return say(state, "slot")
    state["status"] = "confirming"
    say(state, "confirm")
