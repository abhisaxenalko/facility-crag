"""Shared helpers for the evaluation harness: paths, JSONL I/O, answer rendering and fact matching."""

import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
GOLDEN = EVAL_DIR / "golden.jsonl"
OUTPUTS = EVAL_DIR / "outputs.jsonl"
RESULTS = EVAL_DIR / "results"
THRESHOLDS = EVAL_DIR / "thresholds.json"


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- answer rendering
def judge_text(answer: dict[str, Any]) -> str:
    """What the LLM judges read: summary, safety warnings and numbered steps (as a technician sees them)."""
    parts = [answer.get("summary", "")]
    if answer.get("safety_warnings"):
        parts.append("Safety warnings:\n" + "\n".join(f"- {w}" for w in answer["safety_warnings"]))
    if answer.get("steps"):
        lines = []
        for s in answer["steps"]:
            line = f"{s['order']}. {s['instruction']}"
            if s.get("caution"):
                line += f" (Caution: {s['caution']})"
            lines.append(line)
        parts.append("Steps:\n" + "\n".join(lines))
    return "\n\n".join(p for p in parts if p)


def full_text(answer: dict[str, Any]) -> str:
    """Every user-visible field, for the plain-code checks (key facts, safety keywords)."""
    parts = [
        judge_text(answer),
        *answer.get("tools_and_parts", []),
        *answer.get("verification", []),
        *answer.get("escalate_if", []),
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------- fact matching
_RULES: list[tuple[str, str]] = [
    (r"[*`_]", ""),  # markdown emphasis
    (r"[‐-―−]", "-"),  # unicode dashes / minus
    (r"Ω|\bohms\b", " ohm"),
    (r"°\s*c\b", " c"),
    (r"(\d)\s*(?:-|to)\s*(\d)", r"\1-\2"),  # 8.5 to 10.5 / 8.5 - 10.5 -> 8.5-10.5
    (r"(\d)\s*:\s*(100)\b", r"\1 in \2"),  # 1:100 -> 1 in 100
    (r"\b(\d+)\s*(?:minutes?|mins?)\b", r"\1 min"),
    (r"\b(\d+)\s*(?:hours?|hrs?)\b", r"\1 hour"),
    (r"\b(\d+(?:\.\d+)?)\s*(v|ml|bar|ohm|k|a)\b", r"\1 \2"),  # 10v -> 10 v
    (r"\bvdc\b", "v dc"),
    (r"\b(?:extension|ext\.)", "ext"),
    (r"\br\s*-?\s*32\b", "r-32"),
    (r"\bdon't\b|\bdo not\b", "do not"),
    (r"\s+", " "),
]


def normalise(text: str) -> str:
    t = text.lower()
    for pat, rep in _RULES:
        t = re.sub(pat, rep, t)
    return t.strip()


def fact_present(fact: str, text: str) -> bool:
    """A fact is a `|`-separated list of acceptable phrasings; any one, after normalising, is a hit.
    Matches start on a word boundary and allow a plural or -ing/-ed ending ('filter' finds 'filters',
    'flush' finds 'flushing'), so 'red' doesn't match 'reduce'."""
    norm = normalise(text)
    return any(
        re.search(r"(?<!\w)" + re.escape(normalise(alt)) + r"(?:s|es|ing|ed)?(?!\w)", norm)
        for alt in fact.split("|")
        if alt.strip()
    )


def source_heading(passage: dict[str, Any]) -> str:
    """The chunker puts the heading path ('file > Title > 4. Section') on the first line of each chunk."""
    content = str(passage.get("content", ""))
    return content.split("\n", 1)[0]


def source_matches(expected: dict[str, str], passage: dict[str, Any]) -> bool:
    """Same document (the .md or its .pdf twin) and the expected section heading in the chunk's heading path."""
    title = str(passage.get("title", "")).lower()
    return title.startswith(expected["document"].lower()) and expected["section"].lower() in (
        source_heading(passage).lower()
    )
