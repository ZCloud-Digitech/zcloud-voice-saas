"""Step 4: turn the confirmed requirements into a workflow graph and a plain-language blueprint."""

from __future__ import annotations

from api.services.architect.catalog import LANGUAGE_BY_ID, Pack, detect_domain
from api.services.architect.questions import build_questions, clean_text, require_language
from api.services.architect.summary import build_summary, resolve_answers

GROUNDING = (
    "Answer only from this business's own knowledge base and settings. If the answer is not there, "
    "say you will arrange a callback; never guess prices, dates, policies or availability."
)


def _answer(resolved: list[dict], qid: str) -> str:
    entry = next((r for r in resolved if r["id"] == qid), None)
    return f"{entry['label']} ({entry['detail']})" if entry else ""


def detected_languages(language_id: str) -> list[str]:
    names = [LANGUAGE_BY_ID[language_id]["label"]]
    if language_id in ("tamil", "thanglish"):
        names = ["Tamil", "Thanglish"]
    if "English" not in names:
        names.append("English")
    return names


def build_blueprint(*, prompt: str, language_id: str, industry: str | None, answers: dict,
                    agent_name: str | None = None, revision_notes: str | None = None) -> dict:
    lang = require_language(language_id)
    pack: Pack = detect_domain(prompt, industry)
    generated = build_questions(prompt, language_id, industry)
    resolved = resolve_answers(generated["questions"], answers)
    summary = build_summary(prompt, language_id, industry, answers, revision_notes)
    direction = summary["direction"]
    name = clean_text(agent_name, 30) or "Asha"
    brief = clean_text(prompt, 600)
    notes = clean_text(revision_notes, 500)
    tone = _answer(resolved, "tone")
    goal = _answer(resolved, "goal")
    escalation = _answer(resolved, "escalation") or pack.escalation
    qualification = _answer(resolved, "qualification")
    languages = detected_languages(language_id)
    lang_rule = (f"Speak {lang['label']} by default and switch to the caller's language "
                 f"({', '.join(languages)}) whenever they do.")
    persona = (f"You are {name}, a 24/7 AI call agent for {pack.business_word}. Tone: {tone or 'warm and professional'}. "
               f"{lang_rule} {GROUNDING} Keep replies short and natural for a phone call.")
    brief_block = f"Business brief (from the owner): {brief}" + (f"\nOwner's change requests: {notes}" if notes else "")

    if direction == "outbound":
        greeting_text = (f"{lang['hello']}, this is {name} calling from {pack.business_word}. "
                         "Is this a good time for a quick minute?")
        opener = "You placed this call. Introduce yourself, ask if it is a good time, and state why you are calling."
    elif direction == "both":
        greeting_text = f"{lang['hello']}, this is {name} from {pack.business_word}. How can I help you today?"
        opener = ("If you received the call, greet and ask how you can help; if you placed the call, "
                  "introduce yourself and state why you are calling.")
    else:
        greeting_text = f"{lang['hello']}, you have reached {pack.business_word}. This is {name}. How can I help you today?"
        opener = "The caller dialled in. Greet them warmly and ask how you can help."

    nodes = [
        {"id": "start", "type": "startCall", "position": {"x": 0, "y": 0}, "data": {
            "name": "Greeting", "greeting": greeting_text, "greeting_type": "text",
            "prompt": f"{persona}\n{brief_block}\n{opener}"}},
        {"id": "discovery", "type": "agentNode", "position": {"x": 0, "y": 180}, "data": {
            "name": "Discovery & Qualification",
            "prompt": (f"{persona}\nGoal: {goal or 'understand what the caller needs'}.\n"
                       + (f"Qualification: {qualification}.\n" if qualification else "")
                       + "Ask one question at a time, capture the caller's name, need and a callback number.")}},
        {"id": "consult", "type": "agentNode", "position": {"x": -260, "y": 380}, "data": {
            "name": pack.consult_step,
            "prompt": f"{persona}\nYour job now: {pack.consult_goal}. Repeat the details back to confirm before finishing."}},
        {"id": "escalate", "type": "agentNode", "position": {"x": 260, "y": 380}, "data": {
            "name": "Callbacks & Escalation",
            "prompt": (f"{persona}\nEscalation rule: {escalation}. Reassure the caller, collect a callback number and a one-line "
                       "summary, and tell them exactly what happens next. In an emergency, advise calling 112 or 108.")}},
        {"id": "end", "type": "endCall", "position": {"x": 0, "y": 580}, "data": {
            "name": "Polite Close",
            "prompt": f"{persona}\nSummarise what was agreed, thank the caller, and say goodbye in their language."}},
    ]
    edges = [
        ("start", "discovery", "Start discovery", "The greeting is done and the caller has said why they called."),
        ("discovery", "consult", "Move to booking", "The caller's need and key details are captured and the request can be completed."),
        ("discovery", "escalate", "Escalate to team", f"A human is needed: {pack.escalation}."),
        ("discovery", "end", "Answered and done", "The caller's question is fully answered and they need nothing else."),
        ("consult", "end", "Booking complete", "The request is completed and confirmed with the caller."),
        ("consult", "escalate", "Cannot complete", "The request cannot be completed on this call."),
        ("escalate", "end", "Handoff noted", "A callback or handoff has been arranged and explained."),
    ]
    definition = {
        "nodes": nodes,
        "edges": [{"id": f"e{i}", "source": s, "target": t, "data": {"label": label, "condition": cond}}
                  for i, (s, t, label, cond) in enumerate(edges, start=1)],
    }
    direction_label = {"inbound": "Inbound", "outbound": "Outbound", "both": "Inbound & Outbound"}[direction]
    breakdown = [
        {"id": "greeting", "title": "Greeting", "body": f"Opens in {lang['label']}: “{greeting_text}”"},
        {"id": "discovery", "title": "Discovery & Qualification",
         "body": f"Finds out what the caller needs ({goal or 'their request'}), one question at a time, and captures name and callback number."
                 + (f" Qualifies using: {qualification}." if qualification else "")},
        {"id": "booking", "title": "Consultation / Booking", "body": f"{pack.consult_step}: {pack.consult_goal}."},
        {"id": "escalation", "title": "Callbacks & Escalation", "body": f"{escalation[0].upper()}{escalation[1:]}."},
        {"id": "languages", "title": "Detected Languages", "body": ", ".join(languages) + ". Switches automatically when the caller does."},
    ]
    return {
        "name": f"{name} · {pack.label} ({direction_label})",
        "definition": definition,
        "breakdown": breakdown,
        "direction": direction,
        "language": lang["id"],
        "languages": languages,
    }


def still_to_configure(workflow_id: int, direction: str) -> list[dict]:
    items = [
        {"id": "connection", "label": "Confirm your Z Cloud Voice connection",
         "detail": "Your account is connected by Z Cloud; check your plan is active.", "href": "/billing"},
        {"id": "phone", "label": "Connect a phone number",
         "detail": "Attach the number callers will dial" + (" and the number you call from." if direction != "inbound" else "."),
         "href": "/telephony-configurations"},
        {"id": "knowledge", "label": "Upload your business knowledge",
         "detail": "Add FAQs, price lists and timings so the agent answers from your facts.", "href": "/files"},
        {"id": "test", "label": "Test the audio",
         "detail": "Open the Agent Studio and talk to your agent before going live.",
         "href": f"/workflow/{workflow_id}?view=canvas"},
    ]
    return items
