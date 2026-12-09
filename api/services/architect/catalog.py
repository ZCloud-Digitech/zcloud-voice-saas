"""Static catalog for the guided Agent Architect: languages and industry packs.

Everything is deterministic (no model call), so the wizard works for every client regardless of
which providers are configured, and the same answers always produce the same agent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# (id, label, locale, native greeting word). Tamil/Thanglish/English come first.
LANGUAGES = [
    {"id": "tamil", "label": "Tamil", "locale": "ta-IN", "hello": "வணக்கம்"},
    {"id": "thanglish", "label": "Thanglish", "locale": "ta-IN", "hello": "Vanakkam"},
    {"id": "english", "label": "English", "locale": "en-IN", "hello": "Hello"},
    {"id": "hindi", "label": "Hindi", "locale": "hi-IN", "hello": "नमस्ते"},
    {"id": "malayalam", "label": "Malayalam", "locale": "ml-IN", "hello": "നമസ്കാരം"},
    {"id": "telugu", "label": "Telugu", "locale": "te-IN", "hello": "నమస్కారం"},
    {"id": "kannada", "label": "Kannada", "locale": "kn-IN", "hello": "ನಮಸ್ಕಾರ"},
    {"id": "marathi", "label": "Marathi", "locale": "mr-IN", "hello": "नमस्कार"},
]
LANGUAGE_BY_ID = {lang["id"]: lang for lang in LANGUAGES}

DIRECTION_OPTIONS = [
    {"id": "inbound", "label": "Inbound Calls",
     "description": "Answers incoming customer calls 24/7, handles FAQs, and books appointments."},
    {"id": "outbound", "label": "Outbound Calls",
     "description": "Dials leads or customers automatically for reminders, follow-ups, and campaigns."},
    {"id": "both", "label": "Both (Inbound & Outbound)",
     "description": "Full two-way call handling for reception and automated outreach."},
]

CHIPS = [
    {"id": "clinic", "label": "Clinic / Hospital",
     "prompt": "Create a 24/7 Tamil & English clinic receptionist that books appointments and handles urgent calls"},
    {"id": "real_estate", "label": "Real Estate",
     "prompt": "Create a property enquiry agent that qualifies buyers, shares project details and schedules site visits"},
    {"id": "restaurant", "label": "Restaurant",
     "prompt": "Create a restaurant assistant that takes table reservations and answers menu and timing questions"},
    {"id": "education", "label": "Education",
     "prompt": "Create an admissions agent that answers course questions and books counselling calls"},
    {"id": "retail", "label": "Retail / E-commerce",
     "prompt": "Create an order support agent that tracks orders, handles returns and recovers abandoned carts"},
    {"id": "home_services", "label": "Home Services",
     "prompt": "Create a booking agent for plumbing, electrical and repair visits with fast emergency routing"},
]


@dataclass(frozen=True)
class Pack:
    id: str
    label: str
    keywords: tuple[str, ...]
    business_word: str  # how the agent refers to the business
    consult_step: str   # name of the Step-3 stage
    consult_goal: str
    escalation: str
    questions: list[dict] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


def _q(qid: str, text: str, options: list[tuple[str, str, str]]) -> dict:
    return {
        "id": qid, "text": text, "allow_custom": True,
        "options": [{"id": i, "label": label, "description": desc} for i, label, desc in options],
    }


_TONE = _q("tone", "What tone should {lang} callers hear?", [
    ("warm", "Warm & caring", "Friendly, patient, and reassuring: like a favourite front-desk colleague."),
    ("professional", "Crisp & professional", "Polite, efficient and to the point with no small talk."),
    ("energetic", "Upbeat & energetic", "Positive, quick and enthusiastic, ideal for sales and offers."),
])

PACKS: dict[str, Pack] = {
    "clinic": Pack(
        "clinic", "Clinic / Hospital", ("clinic", "hospital", "doctor", "dental", "medical", "patient", "appointment"),
        "the clinic", "Appointment Booking", "find a suitable doctor and slot and confirm the appointment",
        "urgent or emergency symptoms go to a human immediately and the caller is told to dial 112 / 108 if life-threatening",
        [
            _q("goal", "What is the main job of the {lang} receptionist?", [
                ("book", "Book appointments", "Collects the reason for visit, finds a doctor and slot, and confirms it."),
                ("triage", "Answer & triage", "Answers questions about doctors, timings and fees, and flags urgent cases."),
                ("followup", "Follow-ups & reminders", "Calls patients about visits, reports and repeat check-ups."),
            ]),
            _q("escalation", "What should happen with urgent or after-hours calls?", [
                ("transfer", "Transfer to staff", "Rings a named staff number right away when something sounds urgent."),
                ("emergency", "Give emergency guidance", "Advises calling 112 / 108 and takes a callback number for the clinic."),
                ("callback", "Take a callback", "Notes the details and promises a callback when the clinic opens."),
            ]),
            _TONE,
        ],
        ["Clinic hours are taken from your business settings; outside them the agent only takes messages.",
         "The agent never gives medical advice or diagnoses: it only books, informs and escalates.",
         "Fees and doctor availability are shared only if they are in your uploaded knowledge."],
    ),
    "real_estate": Pack(
        "real_estate", "Real Estate", ("property", "real estate", "flat", "apartment", "villa", "plot", "builder", "site visit"),
        "the company", "Site Visit Booking", "qualify the buyer and book a site visit with a sales executive",
        "serious buyers and callback requests are handed to a sales executive with the lead details",
        [
            _q("goal", "What should the {lang} agent achieve on each call?", [
                ("qualify", "Qualify the lead", "Captures budget, location, configuration and buying timeline."),
                ("visit", "Book site visits", "Moves interested callers straight to a scheduled visit."),
                ("info", "Share project details", "Answers about price ranges, amenities and possession dates."),
            ]),
            _q("qualification", "Which buyers count as a hot lead?", [
                ("budget", "Budget matches", "Budget fits at least one available project."),
                ("timeline", "Buying within 3 months", "Ready to decide soon, whatever the budget."),
                ("visit", "Agrees to a visit", "Willing to come and see the property."),
            ]),
            _TONE,
        ],
        ["Prices and availability are quoted only from your uploaded knowledge, never guessed.",
         "Hot leads are flagged for a human callback during business hours."],
    ),
    "restaurant": Pack(
        "restaurant", "Restaurant", ("restaurant", "cafe", "hotel", "menu", "table", "reservation", "biryani", "food"),
        "the restaurant", "Reservation Booking", "take the booking with date, time and party size",
        "complaints and large-group requests are passed to the manager",
        [
            _q("goal", "What is the {lang} agent's main role?", [
                ("reserve", "Table reservations", "Takes date, time and party size and confirms the booking."),
                ("info", "Menu & timing questions", "Answers about dishes, prices, timings and location."),
                ("orders", "Takeaway orders", "Takes simple orders and passes them to the kitchen."),
            ]),
            _q("escalation", "How should complaints and large groups be handled?", [
                ("manager", "Hand to the manager", "Transfers or schedules a call with the manager."),
                ("notes", "Take a note", "Records the details and lets the team follow up."),
                ("apologise", "Apologise & compensate", "Apologises and offers a pre-approved goodwill gesture."),
            ]),
            _TONE,
        ],
        ["Opening hours and table capacity come from your business settings and knowledge.",
         "Reservations are confirmed on the call; a reminder message is a separate setup."],
    ),
    "education": Pack(
        "education", "Education", ("school", "college", "course", "admission", "coaching", "student", "training", "institute"),
        "the institute", "Counselling Booking", "understand the learner's goal and book a counselling session",
        "fee, scholarship and special-case questions go to an admissions counsellor",
        [
            _q("goal", "What should the {lang} admissions agent focus on?", [
                ("enquiry", "Course enquiries", "Explains courses, duration, eligibility and batches."),
                ("counsel", "Book counselling", "Schedules a call or visit with a counsellor."),
                ("followup", "Follow up on leads", "Calls past enquiries to check interest and next steps."),
            ]),
            _q("qualification", "How should a serious applicant be identified?", [
                ("course", "Chose a course", "Has a specific course or batch in mind."),
                ("timeline", "Plans to join soon", "Wants to start in the current or next intake."),
                ("budget", "Fees fit", "Is comfortable with the fee range."),
            ]),
            _TONE,
        ],
        ["Course fees and dates are shared only from your uploaded knowledge.",
         "Parents and students are both treated politely; the agent asks who is calling."],
    ),
    "retail": Pack(
        "retail", "Retail / E-commerce", ("order", "shop", "store", "delivery", "return", "refund", "cart", "ecommerce", "retail"),
        "the store", "Order Resolution", "resolve the order query or capture the request for the support team",
        "refunds, damaged goods and angry customers go to a human agent",
        [
            _q("goal", "What is the {lang} agent's main job?", [
                ("status", "Order status & delivery", "Answers where an order is and when it will arrive."),
                ("returns", "Returns & refunds", "Explains the policy and logs return requests."),
                ("recover", "Recover abandoned carts", "Calls shoppers who left items behind and helps them finish."),
            ]),
            _q("escalation", "When should a human take over?", [
                ("refund", "Refund or damage", "Any refund, damaged-item or wrong-item case."),
                ("angry", "Upset customers", "Whenever the caller sounds frustrated or asks for a person."),
                ("value", "High-value orders", "Orders above a value you choose."),
            ]),
            _TONE,
        ],
        ["Order data is only available if an order system is connected; otherwise the agent takes a note.",
         "Refund promises are never made without a human approval."],
    ),
    "home_services": Pack(
        "home_services", "Home Services", ("plumber", "plumbing", "electrician", "repair", "ac service", "cleaning", "technician", "service visit"),
        "the service team", "Visit Scheduling", "capture the problem and address and schedule a technician visit",
        "emergencies such as leaks, sparks or gas go to the on-call technician immediately",
        [
            _q("goal", "What should the {lang} agent do on each call?", [
                ("book", "Schedule visits", "Collects the issue, address and preferred time and books a visit."),
                ("quote", "Share price estimates", "Gives indicative visit charges from your price list."),
                ("followup", "Follow up after service", "Checks the job went well and offers help."),
            ]),
            _q("escalation", "How should emergencies be handled?", [
                ("oncall", "Call the on-call technician", "Transfers to the technician on duty straight away."),
                ("priority", "Mark as priority", "Books the earliest slot and alerts the team."),
                ("safety", "Give safety advice first", "Shares a short safety tip, then escalates."),
            ]),
            _TONE,
        ],
        ["Service areas and visit charges come from your uploaded knowledge.",
         "Technician availability is confirmed by your team, not promised by the agent."],
    ),
    "other": Pack(
        "other", "General Business", (), "the business", "Request Handling", "understand the request and complete it or capture it for the team",
        "anything the agent cannot answer, or any request for a person, goes to a human",
        [
            _q("goal", "What is the {lang} agent's primary goal?", [
                ("answer", "Answer questions", "Answers common questions about your business."),
                ("capture", "Capture leads", "Collects name, need and callback details."),
                ("book", "Book appointments", "Schedules calls, visits or appointments."),
            ]),
            _q("escalation", "When should the agent hand over to a human?", [
                ("unknown", "When it doesn't know", "Whenever the answer isn't in your knowledge."),
                ("request", "When asked", "As soon as the caller asks for a person."),
                ("upset", "When the caller is upset", "If the caller sounds angry or frustrated."),
            ]),
            _TONE,
        ],
        ["The agent speaks only from your uploaded knowledge and settings; if unsure it takes a message."],
    ),
}


def detect_domain(prompt: str, chip: str | None = None) -> Pack:
    """Chip wins; otherwise the pack whose keywords best match the prompt; else 'other'."""
    if chip and chip in PACKS:
        return PACKS[chip]
    text = (prompt or "").lower()
    best, score = PACKS["other"], 0
    for pack in PACKS.values():
        hits = sum(1 for kw in pack.keywords if kw in text)
        if hits > score:
            best, score = pack, hits
    return best
