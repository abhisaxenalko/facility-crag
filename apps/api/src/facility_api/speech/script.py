"""Turns a structured answer into what gets read aloud.

Deliberately deterministic (no LLM call): only grounded, verified content is spoken, in a fixed
order that puts safety first. Citations and confidence are left for the screen."""

from html import escape

from facility_api.schemas import ResolutionAnswer

MAX_SPOKEN_STEPS = 8
MAX_CHARS = 3000


def answer_script(answer: ResolutionAnswer) -> list[str]:
    parts: list[str] = []
    if answer.safety_warnings:
        parts.append("Safety first. " + " ".join(_sentence(w) for w in answer.safety_warnings))
    if answer.requires_certified_technician:
        parts.append("This job needs a certified technician.")
    parts.append(_sentence(answer.summary))
    steps = answer.steps[:MAX_SPOKEN_STEPS]
    for s in steps:
        parts.append(
            f"Step {s.order}. {_sentence(s.instruction)}"
            + (f" Caution: {_sentence(s.caution)}" if s.caution else "")
        )
    if len(answer.steps) > len(steps):
        parts.append(f"There are {len(answer.steps) - len(steps)} more steps on screen.")
    if answer.escalate_if:
        parts.append("Escalate if: " + "; ".join(answer.escalate_if) + ".")
    out, total = [], 0
    for p in parts:
        if total + len(p) > MAX_CHARS:
            out.append("The rest of the answer is on screen.")
            break
        out.append(p)
        total += len(p)
    return out


def answer_ssml(answer: ResolutionAnswer, voice: str, locale: str) -> str:
    body = '<break time="400ms"/>'.join(escape(p) for p in answer_script(answer))
    return (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{escape(locale)}">'
        f'<voice name="{escape(voice)}"><prosody rate="-5%">{body}</prosody></voice></speak>'
    )


def _sentence(text: str) -> str:
    t = text.strip()
    return t if not t or t[-1] in ".!?" else t + "."
