"""Consent for a payment-mode change. No card data, payment links or model calls."""
import re
from uuid import uuid4

from .agent import ACTIVE, NO, OPT_OUT, confirmed, language_for, normalized
from .replies import LANGUAGES, say

ONLINE = re.compile(r"\b(upi|online|prepaid|prepay|payment link|pay now)\b|ऑनलाइन|प्रीपेड|यूपीआई|ஆன்லைன்|ஆன்லைனில்", re.I)
KEEP = re.compile(
    r"\b(keep cod|keep cash|cash on delivery|pay cash|pay in cash|no thanks|no online|do not|don.t|"
    r"not online|not now|no prepaid|cancel|cod hi|nahi chahiye)\b|नहीं चाहिए|नकद रखना|வேண்டாம்|பணம் தருகிறேன்", re.I)
POLICY = re.compile(r"discount|refund|free delivery|छूट|रिफ़?ंड|मुफ़?्त|தள்ளுபடி|இலவச|பணத்தைத் திருப்ப", re.I)
PRIVATE = re.compile(r"\d|@|https?://|\b(otp|pin|cvv|password)\b", re.I)


def opening(language, amount):
    state = {"flow": "payment", "language": language if language in LANGUAGES else "en",
             "amount": amount, "messages": [], "status": "collecting"}
    say(state, "payment_start")
    return state


def turn(state, raw):
    def record(label):
        state["messages"].append({"sender": "customer", "text": label})

    if OPT_OUT.search(raw):
        record("STOP")
        state.update(status="opted_out", action_id=str(uuid4()), synced=False)
        return
    if state["status"] not in ACTIVE | {"kept_cod"}:
        raise ValueError("Payment selection is closed")
    text = normalized(raw)
    state["language"] = language_for(text, state["language"])
    if re.search(r"\b(kar|karta|bhej|nahi|sakta|hoon|rakho|chahiye)\b", text):
        state["language"] = "hinglish"
    elif re.search(r"\b(pay online|send me|keep cod|switch to prepaid)\b", text):
        state["language"] = "en"

    # A reply to the offer only opens the review step. Consent must be a new turn.
    yes = confirmed(raw)
    if state["status"] == "confirming" and yes:
        record("Prepaid switch confirmed")
        state.update(status="pending", action_id=str(uuid4()))
        return

    state["status"] = "collecting"
    if POLICY.search(raw):
        record("Pricing question")
        return say(state, "payment_policy")
    if text in NO or KEEP.search(raw):
        record("Keep COD")
        state["status"] = "kept_cod"
        return say(state, "payment_keep")
    if PRIVATE.search(raw):
        record("Details hidden")
        return say(state, "payment_private")
    if yes or ONLINE.search(text):
        record("Online payment requested")
        state["status"] = "confirming"
        return say(state, "payment_confirm")
    record("Reply hidden")
    say(state, "payment_start")
