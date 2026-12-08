"""Phase 3: Sheets sync queue, reminder milestones, quota threshold, fallback chain config."""

import asyncio
from types import SimpleNamespace

import pytest

from api import constants
from api.hq import billing_watch
from api.services import gsheets
from api.services.pipecat import ai_failover


@pytest.mark.asyncio
async def test_gsheets_queue_is_nonblocking_and_retries(monkeypatch):
    monkeypatch.setattr(constants, "GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setattr(constants, "GSHEET_AUTH_LOG_ID", "sheet-a")
    monkeypatch.setattr(constants, "GSHEET_BILLING_LOG_ID", "sheet-b")
    real_sleep = asyncio.sleep
    monkeypatch.setattr(gsheets.asyncio, "sleep", lambda *_: real_sleep(0))
    gsheets._queue = gsheets._worker = None
    calls, fail = [], {"n": 1}

    async def fake_append(sheet, tab, row):
        if fail["n"]:
            fail["n"] -= 1
            raise RuntimeError("boom")
        calls.append((sheet, tab, row))

    monkeypatch.setitem(gsheets.sheets_deps, "append", fake_append)
    assert gsheets.record_auth("signup", method="email", email="=cmd()", phone="+911", organization="org_x")
    assert gsheets.record_billing(customer="a@b.c", organization="org_x", plan="Pro", amount_minor=49900,
                                  currency="INR", payment_id="pay_1", source="razorpay", expiry=None)
    await gsheets.flush()
    assert [c[1] for c in calls] == ["Auth_Analytics", "Billing_Ledger"]
    assert calls[0][2][3] == "'=cmd()"  # formula injection neutralised
    assert calls[1][2][4] == "499.00"


def test_gsheets_disabled_without_config(monkeypatch):
    monkeypatch.setattr(constants, "GOOGLE_SERVICE_ACCOUNT_JSON", "")
    assert gsheets.record_auth("login", method="email", email="a@b.c") is False


@pytest.mark.parametrize("days,expected", [(7.0, 7), (6.2, 7), (3.0, 3), (2.5, 3), (1.0, 1), (0.2, 1), (8.0, None)])
def test_reminder_milestones(days, expected):
    assert billing_watch.reminder_milestone(days) == expected


def test_llm_fallback_chain(monkeypatch):
    from api.services.configuration.registry import GoogleLLMService

    primary = GoogleLLMService(api_key="k", model="gemini-3.5-flash-lite")
    cfg = SimpleNamespace(llm=primary)
    monkeypatch.setattr(constants, "FALLBACK_GEMINI_API_KEY", "")
    monkeypatch.setattr(constants, "FALLBACK_OPENAI_API_KEY", "")
    assert ai_failover.llm_fallback_policy(cfg) is None
    monkeypatch.setattr(constants, "FALLBACK_GEMINI_API_KEY", "g")
    monkeypatch.setattr(constants, "FALLBACK_OPENAI_API_KEY", "o")
    policy = ai_failover.llm_fallback_policy(cfg)
    assert [(r.condition.type, r.target.model) for r in policy.rules] == [
        ("error", constants.FALLBACK_GEMINI_SECONDARY_MODEL),
        ("no_output", constants.FALLBACK_OPENAI_MODEL),
    ]


def test_stt_tts_backups(monkeypatch):
    from api.services.configuration.registry import SarvamSTTConfiguration, SarvamTTSConfiguration

    cfg = SimpleNamespace(stt=SarvamSTTConfiguration(api_key="k"), tts=SarvamTTSConfiguration(api_key="k"))
    monkeypatch.setattr(constants, "FALLBACK_DEEPGRAM_API_KEY", "d")
    monkeypatch.setattr(constants, "FALLBACK_CARTESIA_API_KEY", "c")
    assert [c.provider.value for c in ai_failover.stt_backup_configs(cfg)] == ["deepgram"]
    assert [c.provider.value for c in ai_failover.tts_backup_configs(cfg)] == ["cartesia", "deepgram"]
    monkeypatch.setattr(constants, "FALLBACK_DEEPGRAM_API_KEY", "")
    monkeypatch.setattr(constants, "FALLBACK_CARTESIA_API_KEY", "")
    assert ai_failover.stt_backup_configs(cfg) == [] and ai_failover.tts_backup_configs(cfg) == []
