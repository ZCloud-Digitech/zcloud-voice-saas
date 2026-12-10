"""Live call-bridging hooks: mid-call AI->human warm transfer and the outbound carrier->demo bridge."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import constants
from api.hq.demo import carrier, clock
from api.services.phase5 import escalation, live_escalation
from api.services.phase5.live_escalation import LiveEscalation
from api.services.telephony.transfer_event_protocol import TransferEvent, TransferEventType

SETTINGS = escalation.merge_settings({"enabled": True, "human_number": "+919800000000",
                                      "triggers": {"keywords": ["refund"]}})


def make(monkeypatch, *, settings=SETTINGS, answered=True, supports=True):
    speak, end_call = AsyncMock(), AsyncMock()
    provider = MagicMock()
    provider.supports_transfers.return_value = supports
    provider.transfer_call = AsyncMock(return_value={"call_sid": "CA1"})
    manager = MagicMock()
    manager.store_transfer_context = AsyncMock()
    event = TransferEvent(type=TransferEventType.DESTINATION_ANSWERED if answered else TransferEventType.TRANSFER_FAILED,
                          transfer_id="t", original_call_sid="c")
    manager.wait_for_transfer_completion = AsyncMock(return_value=event)
    monkeypatch.setattr("api.services.telephony.call_transfer_manager.get_call_transfer_manager",
                        AsyncMock(return_value=manager))
    esc = AsyncMock(return_value={"id": 7})
    monkeypatch.setattr(escalation, "escalate", esc)
    live = LiveEscalation(organization_id=1, workflow_run_id=5, call_id="c", caller_name="Ravi",
                          caller_number="+911", speak=speak, end_call=end_call,
                          get_provider=AsyncMock(return_value=provider), settings=settings)
    return live, speak, end_call, provider, esc


@pytest.mark.asyncio
async def test_no_trigger_does_nothing(monkeypatch):
    live, speak, end_call, provider, esc = make(monkeypatch)
    assert await live.on_user_text("what are your opening hours?") is None
    speak.assert_not_called()
    esc.assert_not_called()
    provider.transfer_call.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("text,trigger", [
    ("I want to speak to a human", "caller_requested_human"),
    ("this is useless and unacceptable!", "angry_mood"),
    ("I need a refund today", "keyword"),
])
async def test_trigger_speaks_briefs_and_transfers(monkeypatch, text, trigger):
    live, speak, end_call, provider, esc = make(monkeypatch)
    res = await live.on_user_text(text)
    assert res["trigger"] == trigger and res["transferred"] is True
    speak.assert_awaited_once_with(live_escalation.HANDOFF_LINE)
    assert esc.await_args.kwargs["trigger"] == trigger
    assert provider.transfer_call.await_args.kwargs["destination"] == "+919800000000"
    end_call.assert_awaited_once()


@pytest.mark.asyncio
async def test_fires_only_once_per_call(monkeypatch):
    live, _, _, provider, esc = make(monkeypatch)
    await live.on_user_text("real person please")
    assert await live.on_user_text("human agent now") is None
    assert esc.await_count == 1 and provider.transfer_call.await_count == 1


@pytest.mark.asyncio
async def test_unanswered_transfer_apologises_and_keeps_call(monkeypatch):
    live, speak, end_call, _, esc = make(monkeypatch, answered=False)
    res = await live.on_user_text("talk to a human")
    assert res["transferred"] is False
    esc.assert_awaited_once()  # brief still delivered
    end_call.assert_not_called()
    assert speak.await_args_list[-1].args[0] == live_escalation.NO_AGENT_LINE


@pytest.mark.asyncio
async def test_provider_without_transfer_support_and_disabled_org(monkeypatch):
    live, speak, end_call, provider, esc = make(monkeypatch, supports=False)
    assert (await live.on_user_text("talk to a human"))["transferred"] is False
    provider.transfer_call.assert_not_called()
    live2, *_ = make(monkeypatch, settings=escalation.merge_settings({"enabled": False}))
    assert await live2.on_user_text("talk to a human") is None


@pytest.mark.asyncio
async def test_brief_failure_does_not_block_transfer(monkeypatch):
    live, _, end_call, provider, esc = make(monkeypatch)
    esc.side_effect = RuntimeError("db down")
    res = await live.on_user_text("talk to a human")
    assert res["transferred"] is True
    end_call.assert_awaited_once()


# ---------------- carrier -> demo bridge ----------------
def test_answer_xml_and_time_limits():
    assert "<Stream" in carrier.answer_xml("plivo", "wss://x/ws") and "keepCallAlive" in carrier.answer_xml("vobiz", "wss://x")
    assert "<Connect>" in carrier.answer_xml("twilio", "wss://x")
    with pytest.raises(ValueError):
        carrier.answer_xml("telnyx", "wss://x")
    assert carrier.time_limit_kwargs("twilio", 120) == {"TimeLimit": 120}
    assert carrier.time_limit_kwargs("plivo", 120) == {"time_limit": 120}


@pytest.mark.asyncio
async def test_place_call_dials_with_120s_carrier_cutoff(monkeypatch):
    provider = MagicMock(PROVIDER_NAME="plivo")
    provider.initiate_call = AsyncMock(return_value=SimpleNamespace(call_id="abc"))
    monkeypatch.setattr(carrier, "_config_and_provider", AsyncMock(return_value=(SimpleNamespace(organization_id=3), provider)))
    monkeypatch.setattr("api.utils.common.get_backend_endpoints", AsyncMock(return_value=("https://api.test", "wss://api.test")))
    assert await carrier.place_call("+919811111111", "sess1", max_duration=clock.CARRIER_MAX_DURATION) == "abc"
    kw = provider.initiate_call.await_args.kwargs
    assert kw["to_number"] == "+919811111111" and kw["time_limit"] == 120
    assert "/hq/demo/carrier/answer/sess1" in kw["webhook_url"]


def _app(monkeypatch, live):
    row = SimpleNamespace(id=1, organization_id=3)
    provider = MagicMock(PROVIDER_NAME="plivo")
    monkeypatch.setattr(carrier, "_config_and_provider", AsyncMock(return_value=(row, provider)))
    monkeypatch.setattr(carrier, "get_live", lambda sid: live if sid == "s1" else None)
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "")
    app = FastAPI()
    app.include_router(carrier.router)
    return TestClient(app)


def _live():
    return SimpleNamespace(store=SimpleNamespace(get_meta=AsyncMock(return_value={"persona": "Asha"})),
                           end=AsyncMock(), attached=False)


def test_answer_webhook_refuses_unknown_session(monkeypatch):
    client = _app(monkeypatch, _live())
    assert client.post("/hq/demo/carrier/answer/nope").status_code == 403


def test_media_stream_attaches_then_purges_on_hangup(monkeypatch):
    live = _live()
    runner = AsyncMock()
    monkeypatch.setitem(carrier.carrier_deps, "run_media", runner)
    client = _app(monkeypatch, live)
    with client.websocket_connect("/hq/demo/carrier/ws/s1") as ws:
        ws.send_text(json.dumps({"event": "start", "start": {"streamId": "st1", "callId": "c1"}}))
    runner.assert_awaited_once()
    assert runner.await_args.args[-1] == {"stream_id": "st1", "call_id": "c1"}
    live.end.assert_awaited()  # zero-retention purge on hangup


def test_media_stream_rejects_unknown_and_duplicate(monkeypatch):
    live = _live()
    client = _app(monkeypatch, live)
    with pytest.raises(Exception):
        with client.websocket_connect("/hq/demo/carrier/ws/unknown") as ws:
            ws.receive_text()
    live.attached = True
    with pytest.raises(Exception):
        with client.websocket_connect("/hq/demo/carrier/ws/s1") as ws:
            ws.receive_text()
