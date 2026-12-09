"""Step 2: four tailored questions (direction first, then three domain questions)."""

from __future__ import annotations

from api.services.architect.catalog import DIRECTION_OPTIONS, LANGUAGE_BY_ID, detect_domain


class ArchitectError(ValueError):
    pass


def clean_text(value: str | None, limit: int) -> str:
    """Single-line, control-character-free text capped at ``limit`` characters."""
    text = "".join(ch if ch.isprintable() or ch in "\n " else " " for ch in (value or ""))
    return " ".join(text.split())[:limit]


def require_language(language_id: str) -> dict:
    lang = LANGUAGE_BY_ID.get((language_id or "").lower())
    if lang is None:
        raise ArchitectError("Choose one of the supported languages")
    return lang


def build_questions(prompt: str, language_id: str, industry: str | None = None) -> dict:
    lang = require_language(language_id)
    prompt = clean_text(prompt, 600)
    if len(prompt) < 10:
        raise ArchitectError("Describe your agent in a sentence or two (at least 10 characters)")
    pack = detect_domain(prompt, industry)
    questions = [{
        "id": "direction",
        "text": f"Should the {lang['label']} agent receive calls, place calls, or both?",
        "allow_custom": True,
        "options": DIRECTION_OPTIONS,
    }]
    for q in pack.questions:
        questions.append({**q, "text": q["text"].format(lang=lang["label"])})
    return {"domain": pack.id, "domain_label": pack.label, "language": lang["id"], "questions": questions}
