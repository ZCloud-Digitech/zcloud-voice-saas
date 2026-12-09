"""ZCLOUD_MANAGED orgs resolve to the server-side Sarvam/Gemini pool, with failover."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from api import constants
from api.billing import zcloud_key
from api.db import db_client
from api.services.configuration import run_model_configuration as rmc

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(constants, "DEMO_LLM_API_KEY", "g-key")
    monkeypatch.setattr(constants, "DEMO_SARVAM_API_KEY", "s-key")
    monkeypatch.setattr(constants, "FALLBACK_OPENAI_API_KEY", "o-key")
    monkeypatch.setattr(constants, "FALLBACK_DEEPGRAM_API_KEY", "d-key")


def _org(status="ACTIVE", expires=None):
    return {"account_status": status, "plan_expires_at": expires, "plan_name": "Pro"}


def _patch_db(monkeypatch, prefs, org):
    async def get_cfg(org_id, key):
        assert key == "ZCLOUD_MANAGED"
        return SimpleNamespace(value=prefs) if prefs is not None else None

    async def get_org(org_id):
        return org

    monkeypatch.setattr(db_client, "get_configuration", get_cfg, raising=False)
    monkeypatch.setattr(db_client, "billing_get_org", get_org, raising=False)


async def test_managed_org_resolves_to_server_pool(monkeypatch):
    _patch_db(monkeypatch, {"enabled": True, "voice_gender": "male", "language": "Tamil", "speed": 1.2, "tone": "calm"}, _org())
    run = SimpleNamespace(model_configuration_snapshot=None)
    cfg = await rmc.get_effective_ai_model_configuration_for_run(organization_id=1, workflow_run=run)
    assert cfg.llm.provider == "google" and cfg.llm.api_key == "g-key" and cfg.llm.temperature == 0.2
    assert cfg.stt.provider == "sarvam" and cfg.stt.api_key == "s-key" and cfg.stt.language == "ta-IN"
    assert cfg.tts.provider == "sarvam" and cfg.tts.language == "ta-IN" and cfg.tts.speed == 1.2
    assert cfg.tts.voice == constants.DEMO_MALE_VOICES.split(",")[0]


async def test_thanglish_uses_auto_detect_stt(monkeypatch):
    _patch_db(monkeypatch, {"enabled": True, "language": "Thanglish"}, _org())
    cfg = await zcloud_key.managed_configuration_for_org(1)
    assert cfg.stt.language == "unknown" and cfg.tts.language == "ta-IN"


async def test_failover_when_primary_missing_or_failed(monkeypatch):
    _patch_db(monkeypatch, {"enabled": True}, _org())
    monkeypatch.setattr(constants, "DEMO_LLM_API_KEY", "")
    monkeypatch.setattr(constants, "DEMO_SARVAM_API_KEY", "")
    cfg = await zcloud_key.managed_configuration_for_org(1)
    assert (cfg.llm.provider, cfg.stt.provider, cfg.tts.provider) == ("openai", "deepgram", "deepgram")
    monkeypatch.setattr(constants, "DEMO_LLM_API_KEY", "g-key")
    monkeypatch.setattr(constants, "DEMO_SARVAM_API_KEY", "s-key")
    cfg = await zcloud_key.managed_configuration_for_org(1, unavailable={"google", "sarvam"})
    assert (cfg.llm.provider, cfg.stt.provider, cfg.tts.provider) == ("openai", "deepgram", "deepgram")


@pytest.mark.parametrize("prefs,org", [
    (None, _org()),
    ({"enabled": False}, _org()),
    ({"enabled": True}, _org("SUSPENDED")),
    ({"enabled": True}, _org(expires=datetime.now(UTC) - timedelta(days=1))),
])
async def test_not_managed_when_inactive(monkeypatch, prefs, org):
    _patch_db(monkeypatch, prefs, org)
    assert await zcloud_key.managed_configuration_for_org(1) is None
