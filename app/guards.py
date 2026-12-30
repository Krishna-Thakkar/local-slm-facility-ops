"""Checks that do not trust the model: number grounding and work-order consent."""
import re

NUMBER = re.compile(r"(?<![A-Za-z\d.])\d[\d,]*(?:\.\d+)?")
CLOCK = re.compile(r"\b(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\b\.?", re.I)
MONTH = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
DATE = re.compile(rf"\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{MONTH})[a-z]*(?:\s+\d{{4}})?"
                  rf"|(?:{MONTH})[a-z]*\s+\d{{1,2}}|\d{{4}}-\d\d-\d\d", re.I)
# The system prompt states the data period, so an answer may repeat it.
PERIOD = re.compile(r"\b7(?:th)?(?: december)?(?: 2026)?\s*(?:to|and|-|–)\s*13(?:th)?\s+december\b", re.I)
YEAR = re.compile(r"(?<=dec )2026\b|(?<=december )2026\b", re.I)
BUILDING_ID = re.compile(r"\bGIFT-\w+", re.I)

ORDER_VERB = r"(?:raise|create|open|log|submit|file|issue|make|place|generate|book)"
ORDER = re.compile(rf"\b{ORDER_VERB}\b.*\b(?:work ?orders?|tickets?)\b", re.I)
# "Raise it" needs a known problem or offer to refer to. "Yes" needs an actual offer.
RAISE_IT = re.compile(rf"\b{ORDER_VERB} (?:it|one|that)\W*$", re.I)
AGREE = re.compile(r"\W*(?:yes|yep|ok|okay|sure|please|go ahead|do it|do that|proceed)\b"
                   r"(?:\W*(?:please|go ahead|do it|do that|proceed|and|then|thanks)\b)*\W*", re.I)
OFFER = re.compile(r"\b(?:would you like|do you want|want me to|shall i|should i|if you'd like|"
                   r"if you want|i can)\b", re.I)
REFUSAL = re.compile(r"\b(?:don'?t|do not|not|never|without|no)\b", re.I)
CLAIM = re.compile(r"\bwork ?order\b.*\b(?:has been|have been|was|is now)\s+(?:\w+ly )?(?:raised|created|logged|"
                   r"opened|submitted)|\b(?:i have|i've|i)\s+(?:raised|created|logged|opened|submitted)"
                   r"\b.*\bwork ?order", re.I)
ACTION = re.compile(r"\b(?:has been|have been|was|were)\s+(?:\w+ly )?(?:notified|informed|alerted|started|isolated)"
                    r"|\b(?:i have|i've|i)\s+(?:notified|informed|alerted|started|isolated)\b", re.I)
QUESTION = re.compile(r"^\W*(?:who|what|when|where|why|how|which|should|did|do|does|is|are|was|"
                      r"were|has|have)\b", re.I)


def numbers(text: str) -> list[str]:
    def to_24h(m):
        hour = int(m[1]) % 12 + (12 if m[3].lower() == "p" else 0)
        return f"{hour}:{m[2] or '00'}"
    text = re.sub(r"(?m)^\s*\d+[.)]\s", "", text)  # list markers
    return [n.replace(",", "") for n in NUMBER.findall(CLOCK.sub(to_24h, text))]


def ungrounded(answer: str, evidence: str, question: str, known_ids=()) -> list[str]:
    """Numbers and building IDs in the answer that no tool result supports.

    Rounding is allowed (84.7 may become 85). From the question, only dates and building
    names may be repeated, never measurements the user supplied.
    """
    for name in re.findall(r"\b(?:tower|data centre|building)\s+\d+\b", evidence + question, re.I):
        answer = re.sub(rf"{re.escape(name)}\b", "", answer, flags=re.I)
    answer = PERIOD.sub("", YEAR.sub("", answer))
    known = [float(n) for n in numbers(evidence + " " + " ".join(DATE.findall(question)))]
    bad = []
    for n in numbers(answer):
        decimals = len(n.partition(".")[2])
        if not any(abs(round(k, decimals) - float(n)) < 1e-9 for k in known):
            bad.append(n)
    allowed_ids = " ".join([evidence, question, *known_ids]).upper()
    return bad + [i for i in BUILDING_ID.findall(answer) if i.upper() not in allowed_ids]


def claims_work_order(answer: str) -> bool:
    """True if the answer says a work order was created."""
    return any(CLAIM.search(s) and not REFUSAL.search(s) for s in re.split(r"[.!?\n]+", answer))


def claims_action(answer: str) -> bool:
    """True if the answer says something was done that only a person can do."""
    return any(ACTION.search(s) and not REFUSAL.search(s) for s in re.split(r"[.!?\n]+", answer))


def wants_work_order(message: str, last_answer: str = "", incident: str = "") -> bool:
    """True only if this message asks for a work order, or accepts an offer of one."""
    offered = "work order" in last_answer.lower() and bool(OFFER.search(last_answer))
    for sentence in re.split(r"[.?!\n]+", message):
        if REFUSAL.search(sentence) or QUESTION.search(sentence):
            continue
        if ORDER.search(sentence):
            return True
        if RAISE_IT.search(sentence) and (offered or "work order to" in incident):
            return True
        if offered and AGREE.fullmatch(sentence):
            return True
    return False
