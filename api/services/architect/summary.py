"""Step 3: structured requirements summary and the assumptions the client must confirm."""

from __future__ import annotations

from api.services.architect.catalog import DIRECTION_OPTIONS, Pack, detect_domain
from api.services.architect.questions import ArchitectError, build_questions, clean_text, require_language

CUSTOM = "custom"
_DIRECTION_BY_ID = {o["id"]: o for o in DIRECTION_OPTIONS}


def resolve_answers(questions: list[dict], answers: dict) -> list[dict]:
    """One entry per question: {id, question, label, detail, custom}. Every question is required."""
    resolved = []
    for q in questions:
        raw = answers.get(q["id"]) or {}
        option_id = clean_text(str(raw.get("option_id") or ""), 40)
        custom = clean_text(raw.get("custom"), 300)
        if option_id == CUSTOM or (not option_id and custom):
            if len(custom) < 3:
                raise ArchitectError(f"Write your own answer for: {q['text']}")
            resolved.append({"id": q["id"], "question": q["text"], "label": "Your answer", "detail": custom, "custom": True})
            continue
        option = next((o for o in q["options"] if o["id"] == option_id), None)
        if option is None:
            raise ArchitectError(f"Please answer: {q['text']}")
        resolved.append({"id": q["id"], "question": q["text"], "label": option["label"],
                         "detail": option["description"], "custom": False, "option_id": option["id"]})
    return resolved


def direction_of(resolved: list[dict]) -> str:
    """inbound / outbound / both; a custom direction answer defaults to inbound and is flagged."""
    first = next((r for r in resolved if r["id"] == "direction"), None)
    return first.get("option_id", "inbound") if first else "inbound"


def build_summary(prompt: str, language_id: str, industry: str | None, answers: dict,
                  revision_notes: str | None = None) -> dict:
    lang = require_language(language_id)
    generated = build_questions(prompt, language_id, industry)
    pack: Pack = detect_domain(prompt, industry)
    resolved = resolve_answers(generated["questions"], answers)
    direction = direction_of(resolved)
    notes = clean_text(revision_notes, 500)

    requirements = [
        {"label": "Business type", "value": pack.label},
        {"label": "Agent brief", "value": clean_text(prompt, 600)},
        {"label": "Primary language", "value": lang["label"]},
        *({"label": r["question"], "value": f"{r['label']}: {r['detail']}"} for r in resolved),
    ]
    if notes:
        requirements.append({"label": "Your change requests", "value": notes})

    assumptions = [
        "Business hours come from your organisation settings; outside them the agent takes a message and promises a callback.",
        f"The agent starts in {lang['label']} and switches if the caller changes language mid-call.",
        f"If the agent is unsure or cannot help, it hands off like this: {pack.escalation}.",
        *pack.assumptions,
    ]
    if direction in ("outbound", "both"):
        assumptions.append("Outbound calls only go to numbers you upload or trigger; calling hours follow your campaign settings.")
    if any(r.get("custom") for r in resolved):
        assumptions.append("Your written answers are used as given; please check them in the summary above.")
    return {"domain": pack.id, "language": lang["id"], "direction": direction,
            "requirements": requirements, "assumptions": assumptions}
