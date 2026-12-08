"""Zero-downtime AI provider failover for live calls.

* LLM: Gemini 3.5 Flash-Lite (the configured primary) -> Gemini 2.5 Flash -> OpenAI, using the
  existing ``FallbackLLMProcessor`` race (error -> first backup, slow first token -> second).
* STT: configured provider (e.g. Sarvam) -> Deepgram.   TTS: configured provider -> Cartesia -> Deepgram.
  Implemented with Pipecat's ``ServiceSwitcher`` + ``ServiceSwitcherStrategyFailover``.

Backups exist only when their ``FALLBACK_*`` key is set, and building them can never break a call:
on any problem the primary service is returned unchanged. Every switch publishes an ``ai.fallback``
event (visible in /hq-admin) and e-mails/WhatsApps the platform admin.
"""

from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

from api import constants
from api.schemas.llm_fallback import ErrorCondition, FallbackPolicy, FallbackRule, NoOutputCondition
from api.services.configuration.registry import (
    CartesiaTTSConfiguration,
    DeepgramSTTConfiguration,
    DeepgramTTSConfiguration,
    GoogleLLMService,
    OpenAILLMService,
    ServiceProviders,
)

NO_OUTPUT_AFTER_MS = 3000


# ----------------------------------------------------------------------------- alerts


async def _alert(kind: str, failed: str, active: str) -> None:
    try:
        from api.hq import alerts
        from api.hq.events import publish_event

        await publish_event("ai.fallback", None, {"kind": kind, "failed": failed, "active": active})
        await alerts.ai_fallback(kind, failed, active)
    except Exception:  # noqa: BLE001 - alerting must never touch the call
        logger.exception("ai fallback alert failed")


def report_failover(kind: str, failed: str, active: str) -> None:
    """Fire-and-forget alert (safe from sync or async code)."""
    logger.warning("AI failover [{}]: {} -> {}", kind, failed, active)
    try:
        asyncio.get_running_loop().create_task(_alert(kind, failed, active))
    except RuntimeError:
        pass


# ----------------------------------------------------------------------------- LLM


def _identity(cfg: Any) -> tuple[str, str]:
    return (str(getattr(cfg, "provider", "")), str(getattr(cfg, "model", "")))


def llm_fallback_policy(user_config: Any) -> FallbackPolicy | None:
    """Platform default chain when the organisation configured no fallback of its own."""
    primary = getattr(user_config, "llm", None)
    if primary is None or primary.provider == ServiceProviders.DOGRAH:
        return None  # managed services run their own fallbacks
    candidates: list[Any] = []
    if constants.FALLBACK_GEMINI_API_KEY:
        candidates.append(
            GoogleLLMService(api_key=constants.FALLBACK_GEMINI_API_KEY, model=constants.FALLBACK_GEMINI_SECONDARY_MODEL)
        )
    if constants.FALLBACK_OPENAI_API_KEY:
        candidates.append(OpenAILLMService(api_key=constants.FALLBACK_OPENAI_API_KEY, model=constants.FALLBACK_OPENAI_MODEL))
    candidates = [c for c in candidates if _identity(c) != _identity(primary)]
    if not candidates:
        return None
    conditions = [ErrorCondition(), NoOutputCondition(after_ms=NO_OUTPUT_AFTER_MS)]
    rules = [FallbackRule(condition=cond, target=cfg) for cond, cfg in zip(conditions, candidates)]
    return FallbackPolicy(rules=rules)


# ----------------------------------------------------------------------------- STT / TTS


def _switch(kind: str, services: list[Any]):
    from pipecat.pipeline.service_switcher import ServiceSwitcher, ServiceSwitcherStrategyFailover

    switcher = ServiceSwitcher(services=services, strategy_type=ServiceSwitcherStrategyFailover)
    state = {"active": services[0]}

    @switcher.strategy.event_handler("on_service_switched")
    async def _on_switched(_strategy, service):  # noqa: ANN001
        failed = state["active"]
        state["active"] = service
        report_failover(kind, getattr(failed, "name", kind), getattr(service, "name", kind))

    return switcher


def stt_backup_configs(user_config: Any) -> list[Any]:
    primary = getattr(user_config, "stt", None)
    if primary is None or not constants.FALLBACK_DEEPGRAM_API_KEY:
        return []
    if primary.provider == ServiceProviders.DEEPGRAM:
        return []
    return [DeepgramSTTConfiguration(api_key=constants.FALLBACK_DEEPGRAM_API_KEY)]


def tts_backup_configs(user_config: Any) -> list[Any]:
    primary = getattr(user_config, "tts", None)
    if primary is None:
        return []
    out: list[Any] = []
    if constants.FALLBACK_CARTESIA_API_KEY:
        out.append(CartesiaTTSConfiguration(api_key=constants.FALLBACK_CARTESIA_API_KEY))
    if constants.FALLBACK_DEEPGRAM_API_KEY:
        out.append(DeepgramTTSConfiguration(api_key=constants.FALLBACK_DEEPGRAM_API_KEY))
    return [c for c in out if c.provider != primary.provider]


def wrap_stt(primary: Any, user_config: Any, audio_config: Any, *, keyterms=None, correlation_id=None):
    """Primary STT plus keyed backups behind a failover switcher; the primary alone if none."""
    try:
        from api.services.pipecat.service_factory import create_stt_service

        backups = [
            create_stt_service(user_config.model_copy(update={"stt": cfg}), audio_config, keyterms=keyterms,
                               correlation_id=correlation_id)
            for cfg in stt_backup_configs(user_config)
        ]
        return _switch("STT", [primary, *backups]) if backups else primary
    except Exception:  # noqa: BLE001
        logger.exception("STT failover setup failed; continuing with the primary only")
        return primary


def wrap_tts(primary: Any, user_config: Any, audio_config: Any, *, correlation_id=None, organization_id=None):
    try:
        from api.services.pipecat.service_factory import create_tts_service

        backups = [
            create_tts_service(user_config.model_copy(update={"tts": cfg}), audio_config,
                               correlation_id=correlation_id, organization_id=organization_id)
            for cfg in tts_backup_configs(user_config)
        ]
        return _switch("TTS", [primary, *backups]) if backups else primary
    except Exception:  # noqa: BLE001
        logger.exception("TTS failover setup failed; continuing with the primary only")
        return primary
