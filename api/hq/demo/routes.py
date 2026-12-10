"""Live Demo Studio endpoints under /api/v1/hq/demo (HQ admins with demo:write)."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api import constants
from api.hq.demo import carrier, clock, ingest
from api.hq.demo.guard import DemoGuard, DemoGuardError
from api.hq.demo.session import get_live, start_live
from api.hq.demo.ssrf import SsrfError
from api.hq.demo.store import DemoStore
from api.hq.deps import HqPrincipal, require

router = APIRouter(prefix="/hq/demo", tags=["hq-demo"])

# Injectable for tests: the outbound carrier call and the telephony-bridge readiness check.
demo_deps = {"place_call": carrier.place_call, "bridge_ready": lambda: bool(constants.DEMO_TELEPHONY_CONFIG_ID)}


def _store() -> DemoStore:
    return DemoStore()


class CreateSession(BaseModel):
    persona: str = Field(default="Asha", min_length=1, max_length=40)
    gender: str = Field(default="female", pattern="^(male|female)$")


class UrlBody(BaseModel):
    url: str = Field(max_length=2000)


class PhoneBody(BaseModel):
    phone: str = Field(max_length=32)


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=6)


class StartCallBody(BaseModel):
    confirmed: bool = False  # the explicit "Can I call now?" -> Start Call answer


class OfferBody(BaseModel):
    sdp: str
    type: str = "offer"
    pc_id: str | None = None


async def _session_or_404(store: DemoStore, session_id: str) -> dict:
    meta = await store.get_meta(session_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Demo session expired")
    return meta


def _guard_http(exc: DemoGuardError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message, headers={"X-ZCloud-Error": exc.code})


@router.post("/sessions")
async def create_session(body: CreateSession, _: HqPrincipal = Depends(require("demo:write"))):
    sid = await _store().create_session(persona=body.persona.strip(), gender=body.gender)
    return {"session_id": sid, "ttl_seconds": 900}


@router.post("/sessions/{session_id}/knowledge/url")
async def add_url(session_id: str, body: UrlBody, _: HqPrincipal = Depends(require("demo:write"))):
    store = _store()
    await _session_or_404(store, session_id)
    try:
        chunks = await ingest.scrape_website(body.url)
    except (SsrfError, ingest.IngestError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"chunks": await store.save_knowledge(session_id, chunks)}


@router.post("/sessions/{session_id}/knowledge/file")
async def add_file(session_id: str, file: UploadFile = File(...), _: HqPrincipal = Depends(require("demo:write"))):
    store = _store()
    await _session_or_404(store, session_id)
    data = await file.read(ingest.MAX_UPLOAD_BYTES + 1)
    try:
        chunks = ingest.parse_upload(file.filename or "", data)
    except ingest.IngestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"chunks": await store.save_knowledge(session_id, chunks)}


@router.post("/sessions/{session_id}/otp")
async def request_otp(session_id: str, body: PhoneBody, _: HqPrincipal = Depends(require("demo:write"))):
    try:
        await DemoGuard(_store()).send_otp(session_id, body.phone)
    except DemoGuardError as exc:
        raise _guard_http(exc) from exc
    return {"sent": True, "ttl_seconds": 300}


@router.post("/sessions/{session_id}/otp/verify")
async def verify_otp(session_id: str, body: CodeBody, _: HqPrincipal = Depends(require("demo:write"))):
    try:
        await DemoGuard(_store()).verify_otp(session_id, body.code)
    except DemoGuardError as exc:
        raise _guard_http(exc) from exc
    return {"verified": True, "next": "confirm", "prompt": "Can I call now?"}


@router.post("/sessions/{session_id}/call/start")
async def start_call(session_id: str, body: StartCallBody, _: HqPrincipal = Depends(require("demo:write"))):
    """Places the outbound call only after OTP verification AND an explicit confirmation."""
    store = _store()
    meta = await _session_or_404(store, session_id)
    if not demo_deps["bridge_ready"]() or demo_deps["place_call"] is None:
        raise HTTPException(
            status_code=501,
            detail="Outbound demo calls need a telephony bridge (DEMO_TELEPHONY_CONFIG_ID); not configured.",
        )
    try:
        phone = await DemoGuard(store).confirm_and_reserve_call(session_id, confirmed=body.confirmed)
    except DemoGuardError as exc:
        raise _guard_http(exc) from exc
    start_live(session_id, store, meta["gender"])
    try:
        await demo_deps["place_call"](phone, session_id, max_duration=clock.CARRIER_MAX_DURATION)
    except Exception as exc:  # noqa: BLE001
        live = get_live(session_id)
        if live:
            await live.end()
        raise HTTPException(status_code=502, detail="The carrier could not place the call") from exc
    return {"calling": True, "max_seconds": clock.HARD_LIMIT_SECONDS}


@router.post("/sessions/{session_id}/webrtc/offer")
async def webrtc_offer(session_id: str, body: OfferBody, _: HqPrincipal = Depends(require("demo:write"))):
    """In-browser audio test. Returns the SDP answer; the pipeline runs in the background."""
    store = _store()
    meta = await _session_or_404(store, session_id)
    if get_live(session_id) is not None:
        raise HTTPException(status_code=409, detail="A demo call is already running for this session")
    if not (constants.DEMO_SARVAM_API_KEY and constants.DEMO_LLM_API_KEY):
        raise HTTPException(status_code=501, detail="Demo voice providers are not configured (DEMO_SARVAM_API_KEY / DEMO_LLM_API_KEY)")
    from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection

    from api.hq.demo.pipeline import run_browser_demo
    from api.routes.webrtc_signaling import filter_outbound_sdp, get_ice_servers

    demo = start_live(session_id, store, meta["gender"])
    try:
        pc = SmallWebRTCConnection(ice_servers=get_ice_servers(), connection_timeout_secs=60)
        await pc.initialize(sdp=body.sdp, type=body.type)
        answer = pc.get_answer()
    except Exception as exc:  # noqa: BLE001
        await demo.end()
        raise HTTPException(status_code=502, detail="Could not start the audio connection") from exc
    asyncio.create_task(run_browser_demo(pc, demo, meta["persona"]))
    return {"sdp": filter_outbound_sdp(answer["sdp"]), "type": "answer", "pc_id": answer.get("pc_id")}


@router.get("/sessions/{session_id}/telemetry")
async def telemetry(session_id: str, _: HqPrincipal = Depends(require("demo:write"))):
    """Server-sent events: countdown, mood badge and grounding flag. No transcript, ever."""
    store = _store()
    await _session_or_404(store, session_id)

    async def stream():
        while True:
            data = await store.get_telemetry(session_id)
            meta = await store.get_meta(session_id)
            if meta is None:
                yield "event: end\ndata: {}\n\n"
                return
            payload = data or {"countdown": "02:00", "mood": "neutral", "phase": "idle", "ended": False}
            payload["grounded_in_knowledge"] = bool(meta.get("grounded"))
            yield f"data: {json.dumps(payload)}\n\n"
            if payload.get("ended"):
                return
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@router.delete("/sessions/{session_id}")
async def end_session(session_id: str, _: HqPrincipal = Depends(require("demo:write"))):
    """End the session and purge everything (knowledge, phone, OTP, telemetry)."""
    live = get_live(session_id)
    if live:
        await live.end()
    else:
        await _store().purge(session_id)
    return {"purged": True}
