"""Outbound carrier-to-demo audio bridge (``DEMO_TELEPHONY_CONFIG_ID``).

The verified "Can I call now?" -> OK call is dialled through the configured Plivo/Vobiz/Twilio trunk;
when the callee answers, the carrier media stream is attached to the ephemeral Redis demo session
(same Sarvam voice, grounding, mood adaptation and 120s clock as the browser demo). A carrier-side
time limit AND the Pipecat clock both cut the call at 120s; hangup purges every demo key.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket
from fastapi.responses import Response
from loguru import logger

from api import constants
from api.db import db_client
from api.hq.demo import clock
from api.hq.demo.session import get_live
from api.services.telephony import ws_auth

router = APIRouter(prefix="/hq/demo/carrier", tags=["hq-demo-carrier"])

_STREAM_PROVIDERS = {"plivo": "plivo", "vobiz": "plivo", "twilio": "twilio"}
# Injectable for tests: how the media pipeline is launched once the carrier stream is up.
carrier_deps: dict[str, Any] = {"run_media": None}


def _token(session_id: str, org_id: int) -> str:
    return ws_auth.mint_ws_token("demo", org_id, session_id) or ""


def _token_ok(session_id: str, org_id: int, token: str | None) -> bool:
    if not ws_auth.token_configured():
        return True  # no secret configured: the one-shot live-session check below is the gate
    return ws_auth.verify_ws_token("demo", org_id, session_id, token)


def answer_xml(provider_name: str, ws_url: str) -> str:
    """Provider XML that streams call audio to ``ws_url``."""
    family = _STREAM_PROVIDERS.get(provider_name)
    if family == "twilio":
        return f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect><Stream url="{ws_url}"/></Connect></Response>'
    if family == "plivo":
        return ('<?xml version="1.0" encoding="UTF-8"?><Response><Stream bidirectional="true" keepCallAlive="true" '
                f'contentType="audio/x-mulaw;rate=8000">{ws_url}</Stream></Response>')
    raise ValueError(f"Demo carrier bridge does not support provider '{provider_name}'")


def time_limit_kwargs(provider_name: str, seconds: int) -> dict[str, Any]:
    """Hard carrier-side cutoff, independent of our process staying alive."""
    return {"TimeLimit": seconds} if provider_name == "twilio" else {"time_limit": seconds}


async def _config_and_provider():
    from api.services.telephony.factory import get_telephony_provider_by_id

    cfg_id = constants.DEMO_TELEPHONY_CONFIG_ID
    row = await db_client.get_telephony_configuration(int(cfg_id)) if str(cfg_id).isdigit() else None
    if row is None or getattr(row, "inactive", False):
        raise RuntimeError("DEMO_TELEPHONY_CONFIG_ID does not point to an active telephony configuration")
    provider = await get_telephony_provider_by_id(row.id, row.organization_id)
    if provider.PROVIDER_NAME not in _STREAM_PROVIDERS:
        raise RuntimeError(f"Demo bridge supports Plivo/Vobiz/Twilio, not '{provider.PROVIDER_NAME}'")
    return row, provider


async def place_call(phone: str, session_id: str, *, max_duration: int = clock.CARRIER_MAX_DURATION) -> str:
    """Dial ``phone`` via the demo trunk with a carrier time limit. Returns the carrier call id."""
    from api.utils.common import get_backend_endpoints

    row, provider = await _config_and_provider()
    backend, _ = await get_backend_endpoints()
    answer_url = (f"{backend}/api/v1/hq/demo/carrier/answer/{quote(session_id)}"
                  f"?token={_token(session_id, row.organization_id)}")
    result = await provider.initiate_call(
        to_number=phone, webhook_url=answer_url, **time_limit_kwargs(provider.PROVIDER_NAME, max_duration))
    logger.info("demo carrier call placed via {}", provider.PROVIDER_NAME)
    return result.call_id


@router.api_route("/answer/{session_id}", methods=["GET", "POST"])
async def answer(session_id: str, request: Request, token: str | None = Query(default=None)):
    """Carrier answer webhook: returns the stream XML only for a live, confirmed demo session."""
    row, provider = await _config_and_provider()
    live = get_live(session_id)
    if live is None or not _token_ok(session_id, row.organization_id, token):
        raise HTTPException(status_code=403, detail="Unknown or expired demo call")
    from api.utils.common import get_backend_endpoints

    _, wss = await get_backend_endpoints()
    ws_url = f"{wss}/api/v1/hq/demo/carrier/ws/{quote(session_id)}?token={_token(session_id, row.organization_id)}"
    return Response(content=answer_xml(provider.PROVIDER_NAME, ws_url.replace("&", "&amp;")), media_type="application/xml")


async def read_stream_start(websocket: WebSocket, provider_name: str) -> dict[str, str]:
    """Consume carrier handshake frames until the ``start`` event; returns transport kwargs."""
    for _ in range(5):
        msg = json.loads(await websocket.receive_text())
        if msg.get("event") != "start":
            continue
        start = msg.get("start", {})
        if _STREAM_PROVIDERS[provider_name] == "twilio":
            sid, call = start.get("streamSid"), start.get("callSid")
            if sid and call:
                return {"stream_sid": sid, "call_sid": call}
        else:
            sid = start.get("streamId") or msg.get("streamId")
            call = start.get("callId") or start.get("callUUID")
            if sid and call:
                return {"stream_id": sid, "call_id": call}
        break
    raise ValueError("carrier start event missing stream/call id")


@router.websocket("/ws/{session_id}")
async def media_ws(websocket: WebSocket, session_id: str, token: str | None = None):
    await websocket.accept()
    live = get_live(session_id)
    try:
        row, provider = await _config_and_provider()
        if live is None or getattr(live, "attached", False) or not _token_ok(session_id, row.organization_id, token):
            await websocket.close(code=4403, reason="Unknown or expired demo call")
            return
        live.attached = True  # one carrier stream per demo session
        kwargs = await read_stream_start(websocket, provider.PROVIDER_NAME)
        runner = carrier_deps["run_media"] or run_carrier_media
        meta = await live.store.get_meta(session_id) or {}
        await runner(websocket, provider.PROVIDER_NAME, row, live, meta.get("persona", "Asha"), kwargs)
    except Exception:  # noqa: BLE001 - whatever happens, the zero-retention purge below must run
        logger.exception("demo carrier media failed")
    finally:
        if live is not None:
            await live.end()


async def run_carrier_media(websocket, provider_name, row, live, persona, transport_kwargs) -> None:
    from api.enums import WorkflowRunMode  # noqa: F401  (keeps enum import side effects consistent)
    from api.hq.demo.pipeline import run_demo_pipeline
    from api.services.pipecat.audio_config import create_audio_config
    from api.services.telephony import registry

    audio_config = create_audio_config(provider_name)
    transport = await registry.get(provider_name).transport_factory(
        websocket, 0, audio_config, row.organization_id, telephony_configuration_id=row.id, **transport_kwargs)
    await run_demo_pipeline(transport, audio_config, live, persona)
