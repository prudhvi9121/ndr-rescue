"""A courier's refusal code is not permission to return the parcel."""
import re
from uuid import uuid4

from . import agent
from .payment import POLICY
from .replies import LANGUAGES, say

REASONS = {
    "not_ordered": "Customer confirmed they did not order this shipment",
    "declined": "Customer confirmed return to seller",
}
NOT_ORDERED = re.compile(
    r"\b(?:never ordered|did not order|didn'?t order|not my order|order (?:hi )?nahi kiya"
    r"|(?:did not|didn'?t|never) place(?:d)? (?:this|the|any) order)\b"
    r"|ऑर्डर नहीं किया|ஆர்டர் செய்யவில்லை")
# Outside a refusal conversation "no", "cancel" and "don't want" can refer
# to a payment option, address edit or delivery slot. Require a parcel decision.
PARCEL_REFUSAL = re.compile(
    r"\b(?:(?:cancel|return|refuse|reject|decline) (?:(?:this|the|my) )?(?:order|package|parcel|shipment|item)"
    r"|(?:refuse|reject) (?:(?:the|this) )?delivery"
    r"|return (?:it|to (?:the )?seller)|send (?:(?:it|this|(?:this|the) (?:package|parcel|order)) )?back"
    r"|(?:don'?t|do not|no longer) want (?:it\b|(?:this|the|my) (?:order|package|parcel|shipment|item))"
    r"|(?:order|parcel|package) (?:ko )?(?:cancel|nahi chahiye)|(?:wapas|vaapas) (?:bhej\w*|le jao))\b"
    r"|(?:ऑर्डर|पार्सल|सामान) (?:को )?(?:रद्द|नहीं चाहिए)|वापस भेज"
    r"|(?:ஆர்டர்|பார்சல்|பொருள்) (?:ரத்து|வேண்டாம்)|திருப்பி அனுப்ப")
RETURN = re.compile(
    r"\b(?:cancel|return|send (?:it )?back|don't want|do not want|no longer want|"
    r"nahi chahiye|wapas|vaapas)\b|रद्द|वापस|नहीं चाहिए|ரத்து|திருப்பி|வேண்டாம்")
KEEP = re.compile(
    r"\b(?:keep (?:it|order|the order)|i still want|i want it|try again|reschedule|"
    r"deliver again|(?:don't|do not|dont|never) (?:want to )?(?:cancel|return|refuse|reject|send .{0,24}back)|"
    r"cancel (?:the |my )?return|cancel mat|wapas mat|mat bhej\w*|"
    r"dobara|abhi nahi|not today|another day|not available|not now)\b"
    r"|दोबारा|रद्द मत|वापस मत|आज नहीं|மீண்டும்|ரத்து வேண்டாம்|திருப்பி அனுப்ப வேண்டாம்|இன்று வேண்டாம்")
UNCERTAIN = re.compile(
    r"\b(?:maybe|if|unless|unsure|not sure|wait|later today|not anymore today|"
    r"don't know|can i|what if|bus stop|but|or)\b|[?？]|शायद|ஒருவேளை")
DEFER = re.compile(
    r"\b(?:not today|not now|another day|later|not home|not available|abhi nahi|aaj nahi|"
    r"(?:can't|cannot|don't want|can't accept).{0,30}(?:today|now))\b|आज नहीं|இன்று வேண்டாம்")
CONFIRM = {"confirm return", "yes return it", "yes cancel it", "haan wapas bhejo",
           "वापसी की पुष्टि करें", "திருப்பி அனுப்ப உறுதி"}


def interrupts(raw):
    lower = raw.casefold().replace("’", "'")
    return bool(NOT_ORDERED.search(lower) or PARCEL_REFUSAL.search(lower))


def resume_original(state):
    """Keeping the parcel must not bypass an unfinished address or COD decision."""
    reason = state.get("report_reason")
    if reason == "ADDRESS_ISSUE" and not state.get("address_verified"):
        state.update(flow="address", status="collecting", address={})
        prompt = "address_start"
    elif reason == "COD_NOT_READY":
        state.update(flow="payment", status="collecting")
        prompt = "payment_start"
    else:
        return False
    state.pop("refusal_ndr", None)
    state["messages"].append({"sender": "customer", "text": "Keep order"})
    say(state, prompt)
    return True


def opening(language, ndr_id):
    state = {"flow": "refusal", "refusal_ndr": ndr_id, "status": "collecting",
             "language": language if language in LANGUAGES else "en",
             "date": None, "slot": None, "messages": []}
    say(state, "refusal_start")
    return state


def turn(state, raw, today, infer=agent.infer_local):
    def record(label):
        state["messages"].append({"sender": "customer", "text": label})

    if agent.OPT_OUT.search(raw):
        record("STOP")
        state.pop("return_reason", None)
        state.update(status="opted_out", date=None, slot=None, action_id=str(uuid4()), synced=False)
        return
    if state["status"] not in agent.ACTIVE:
        raise ValueError("Conversation is closed")
    lower = raw.casefold().replace("’", "'")
    text = agent.normalized(lower)
    state["language"] = agent.language_for(text, state["language"])
    if re.search(r"\b(wapas|chahiye|karo|maine|dobara|karna|nahi kiya)\b", text):
        state["language"] = "hinglish"
    elif re.search(r"\b(never ordered|keep order|return to seller|don't want)\b", lower):
        state["language"] = "en"

    # Consent applies only to the current, unambiguous return question.
    reviewing = state["flow"] == "rto" and state["status"] == "confirming"
    explicit = lower.strip().rstrip(".!।").replace("yes, ", "yes ") in CONFIRM
    if reviewing and (explicit or agent.confirmed(raw)):
        record("Return confirmed")
        state.update(status="pending", action_id=str(uuid4()))
        return

    scheduling = state["flow"] == "reattempt"
    state.pop("return_reason", None)
    if agent.ABUSE.search(lower):
        return agent.close_abuse(state)
    if POLICY.search(lower):
        record("Pricing question")
        state.update(flow="refusal", status="collecting", date=None, slot=None)
        return say(state, "return_policy")

    defer = DEFER.search(lower)
    keep = defer or KEEP.search(lower) or (reviewing and text in agent.NO)
    unordered = NOT_ORDERED.search(lower)
    wants_return = unordered or PARCEL_REFUSAL.search(lower) or RETURN.search(lower)
    # Explicit delivery preferences can replace a pending return. Never treat
    # a mixed or conditional reply as confirmation of either action.
    if not wants_return and not defer and not (reviewing and text in agent.NO):
        day, slot, _ = agent.extract(text, today, lambda _: None)
        if (scheduling and not keep) or day or slot:
            if not scheduling and resume_original(state):
                return
            if not scheduling:
                state.update(flow="reattempt", status="collecting", date=None, slot=None)
            return agent.turn(state, raw, today, infer)
    if keep:
        if resume_original(state):
            return
        record("Keep order")
        state.update(flow="reattempt", status="collecting", date=None, slot=None)
        return say(state, "keep_order")
    if wants_return and not UNCERTAIN.search(lower) and not (scheduling and text == "cancel"):
        reason = "not_ordered" if unordered else "declined"
        record("Order disputed" if unordered else "Return requested")
        state.update(flow="rto", status="confirming", return_reason=reason, date=None, slot=None)
        return say(state, "return_confirm")
    record("Clarification needed")
    state.update(flow="refusal", status="collecting", date=None, slot=None)
    say(state, "refusal_start")
