"""Tenant locale defaults, live clock and single-tenant prompt content."""

import datetime as dt

from zcloud_ai_telecaller.prompt_builder import (
    build_clinic_system_prompt,
    match_deterministic_clinic_query,
)
from zcloud_ai_telecaller.runtime_client import AgentRuntimeConfig
from zcloud_ai_telecaller.tenant_locale import (
    clinic_contact,
    current_datetime_text,
    dial_code,
    emergency_numbers,
    normalize_phone,
)


def _config(**overrides):
    base = dict(
        tenant_id="tenant-a",
        agent_id="agent-a",
        agent_version_id="v1",
        name="Receptionist",
        prompt="You are the receptionist for Clinic A.",
        greeting="Hello",
    )
    base.update(overrides)
    return AgentRuntimeConfig(**base)


def test_india_defaults_when_profile_is_empty():
    assert dial_code({}) == "+91"
    assert emergency_numbers(None) == "112 (ambulance 108)"
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("09876543210") == "+919876543210"
    assert normalize_phone("+14155550123") == "+14155550123"


def test_tenant_profile_overrides_locale():
    profile = {"dialCode": "+1", "emergencyNumbers": "911", "phone": "+14155550123"}
    assert dial_code(profile) == "+1"
    assert emergency_numbers(profile) == "911"
    assert clinic_contact(profile) == "+14155550123"
    assert normalize_phone("4155550123", dial_code(profile)) == "+14155550123"


def test_missing_phone_never_becomes_a_made_up_number():
    assert "555" not in clinic_contact({})
    assert clinic_contact({}) == "the clinic front desk"


def test_live_datetime_uses_tenant_timezone():
    moment = dt.datetime(2026, 12, 2, 12, 30, tzinfo=dt.timezone.utc)
    assert current_datetime_text("Asia/Kolkata", moment) == "Wednesday, 02 December 2026, 06:00 PM (Asia/Kolkata)"
    assert "(Asia/Kolkata)" in current_datetime_text("Not/AZone", moment)  # falls back to India


def test_prompt_contains_live_clock_and_only_this_tenants_facts():
    prompt = build_clinic_system_prompt(
        _config(
            clinic_profile={
                "name": "Clinic A",
                "phone": "+919876543210",
                "address": "12 Anna Salai, Chennai",
                "timezone": "Asia/Kolkata",
                "services": ["Dental Cleaning"],
                "emergencyNumbers": "112 (ambulance 108)",
            },
            knowledge_base=[{"title": "Fees", "content": "Consultation is Rs 500."}],
            business_hours={"schedule": {"monday": {"open": "09:00", "close": "17:00", "closed": False}}},
        )
    )
    assert "CURRENT DATE AND TIME" in prompt and "(Asia/Kolkata)" in prompt
    assert "Clinic A" in prompt and "Dental Cleaning" in prompt and "Fees" in prompt
    assert "Consultation is Rs 500." not in prompt  # KB content is retrieved per question, never in the prompt
    assert "112" in prompt
    assert "911" not in prompt and "555" not in prompt and "Apollo" not in prompt


def test_prompt_does_not_invent_services_hours_phone_or_knowledge():
    prompt = build_clinic_system_prompt(_config(clinic_profile={"name": "Clinic B"}))
    assert "Not configured" in prompt
    assert "do not claim any service" in prompt
    assert "No knowledge documents configured" in prompt
    for invented in ("Dental Cleaning", "Monday through Friday", "555", "911", "Urgent Care Triage"):
        assert invented not in prompt


def test_fast_path_admits_missing_data_instead_of_guessing():
    cfg = _config(clinic_profile={"name": "Clinic B"})
    for query in ("what are your opening hours", "what is your address", "what is your phone number", "what services do you offer"):
        reply, _tool = match_deterministic_clinic_query(query, cfg)
        assert "do not have" in reply
        assert "555" not in reply


def test_emergency_fast_path_uses_tenant_emergency_numbers():
    cfg = _config(clinic_profile={"name": "Clinic A", "emergencyNumbers": "112 (ambulance 108)"})
    reply, tool = match_deterministic_clinic_query("I have severe chest pain", cfg)
    assert tool == "escalate_medical_emergency"
    assert "112" in reply and "911" not in reply
