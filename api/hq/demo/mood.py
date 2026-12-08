"""Fast, deterministic per-turn caller-mood detection (angry / urgent / curious / neutral)."""

from __future__ import annotations

import re

MOODS = ("angry", "urgent", "curious", "neutral")
_ANGRY = {"angry", "ridiculous", "useless", "worst", "terrible", "waste", "stupid", "frustrated", "annoying",
          "complaint", "unacceptable", "cheat", "fraud", "pathetic", "disgusting", "irritating", "kovam", "tholla"}
_URGENT = {"urgent", "urgently", "hurry", "quickly", "quick", "asap", "immediately", "now", "fast", "emergency",
           "rush", "hurry", "seekiram", "seekirama", "sikkiram"}
_CURIOUS = {"how", "why", "what", "which", "tell", "explain", "details", "interested", "curious", "works", "more",
            "enna", "eppadi", "yen", "enge", "evvalavu"}
_WORD = re.compile(r"[\w஀-௿']+", re.UNICODE)


def detect_mood(text: str, *, words_per_second: float | None = None) -> str:
    """Return one of MOODS. ``words_per_second`` (speech rate) nudges toward 'urgent'."""
    words = [w.lower() for w in _WORD.findall(text or "")]
    if not words:
        return "neutral"
    angry = sum(w in _ANGRY for w in words)
    urgent = sum(w in _URGENT for w in words)
    curious = sum(w in _CURIOUS for w in words)
    letters = [c for c in (text or "") if c.isalpha()]
    shouting = len(letters) > 8 and sum(c.isupper() for c in letters) / len(letters) > 0.7
    if shouting:
        angry += 2
    angry += min((text or "").count("!"), 3) // 2
    if words_per_second is not None and words_per_second > 3.8:
        urgent += 1
    if angry >= 1 and angry >= urgent:
        return "angry"
    if urgent >= 1:
        return "urgent"
    if curious >= 1 or "?" in (text or ""):
        return "curious"
    return "neutral"
