"""Moved out of tests/unit/api/test_no_claims.py by TICKET-945, so that no test file imports another."""

from __future__ import annotations

NEVER_USED = [
    "tilt",
    "revenge",
    "emotional",
    "psychology",
    "disease",
    "cure",
    "edge",
    "alpha",
    "expectancy",
    "discipline",
    "mistake",
    "should have",
    "signal",
    "tip",
    # Added from the Scope engineering handoff, section 6 (27 Oct). "your plan / your
    # system / your rule" are TR-006: the engine never attributes a behaviour to his
    # intention.
    "guaranteed",
    "profitable",
    "winning",
    "guru",
    "mentor",
    "fund",
    "platform",
    "dna",
    "ai-powered",
    "no issues detected",
    "your plan",
    "your system",
    "your rule",
]


# Verdict words: a label that calls a part of his trading good or bad. None may appear on a
# screen, except the three the founder ruled in on 18 Dec and renamed to P&L attribution terms on
# 19 Dec, each by name and only at the place named here: the clock's hour rows, set by
# services/production/mirror/hour_labels.py.
VERDICT_WORDS = [
    "leak",
    "drain",
    "best window",
    "worst window",
    "weak spot",
    "weakness",
    "bleeding",
    "best hour",
    "worst hour",
    "detractor",
    "contributor",
]
ALLOWED_VERDICT_LABELS = {
    "Largest detractor": "scope/_clock_book.html",
    "Detractor": "scope/_clock_book.html",
    "Top contributor": "scope/_clock_book.html",
}


# Signed phrases that hold a never-use word, each by name and only in the templates named here:
# "Your edge" is the Start here finding on Home's Account progress card (D9 signed on
# TICKET-1362, comment 18926). Elsewhere "edge" stays refused.
SIGNED_PHRASES = {
    "your edge": {"home/_account_progress.html"},
}


def without_signed_phrases(template: str, body: str) -> str:
    """The template's lowercased text with the phrases signed for it taken out."""
    for phrase, where in SIGNED_PHRASES.items():
        if template in where:
            body = body.replace(phrase, " ")
    return body


def verdict_words_in(text: str, allowed: bool = False) -> list[str]:
    """The verdict words in ``text``, whole words, case ignored. With ``allowed``, a text that is
    exactly one of the allowed labels is passed; the words inside a longer sentence are not."""
    import re

    if allowed and text.strip() in ALLOWED_VERDICT_LABELS:
        return []
    low = text.lower()
    return [w for w in VERDICT_WORDS if re.search(rf"\b{re.escape(w)}\b", low)]


# The rule is that the product never explains the TRADER's behaviour. Explaining its
# own is not only permitted but required -- "shown because this is a development
# account" is the kind of sentence that makes a product legible. So the patterns
# below are anchored to the trader: "you ... because", not "because" alone. The
# first version banned the bare word and fired on the draft-text warning, which
# would have meant writing worse English everywhere to satisfy a test.
CLAIM_PATTERNS = [
    (r"\byou\b[^.]{0,80}\bbecause\b", "asserts a cause for the trader's behaviour"),
    (r"\byour\b[^.]{0,80}\bbecause\b", "asserts a cause for the trader's behaviour"),
    (r"\bcaused by\b", "asserts a cause"),
    (r"\bthe cause of\b", "asserts a cause"),
    (r"\bdue to\b", "asserts a cause"),
    (r"\bled to\b", "asserts a cause"),
    (r"\byou should\b", "recommends"),
    (r"\bwe recommend\b", "recommends"),
    (r"\btry to\b", "recommends"),
    (r"\byour score\b", "grades"),
    (r"\bwe estimate\b", "estimates what is not in the file"),
    (r"\bcost you\b", "estimates what a habit cost"),
    (r"\byou tend to\b", "generalises beyond the count"),
    (r"\bthis means\b", "interprets rather than counts"),
]
