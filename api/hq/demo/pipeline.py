"""In-browser live demo: SmallWebRTC audio -> STT -> grounded LLM -> TTS, with the 120s clock.

No workflow, workflow run or transcript is created; the only state is the Redis session.
NOTE: the audio path needs real provider keys and a browser, so it is exercised manually, not in
unit tests. The pure logic (grounding, mood, clock, analyzer) is unit tested.
"""

from __future__ import annotations

import asyncio

from loguru import logger

from api import constants
from api.hq.demo import clock, prompt
from api.hq.demo.processors import DemoLatencyProbe, DemoTurnProcessor
from api.hq.demo.session import LiveDemo, voice_candidates


def demo_model_configuration(voice: str):
    from api.schemas.ai_model_configuration import EffectiveAIModelConfiguration
    from api.services.configuration.registry import (
        GoogleLLMService,
        SarvamSTTConfiguration,
        SarvamTTSConfiguration,
    )

    return EffectiveAIModelConfiguration(
        llm=GoogleLLMService(api_key=constants.DEMO_LLM_API_KEY, model=constants.DEMO_LLM_MODEL),
        stt=SarvamSTTConfiguration(api_key=constants.DEMO_SARVAM_API_KEY),
        tts=SarvamTTSConfiguration(api_key=constants.DEMO_SARVAM_API_KEY, voice=voice),
    )


def build_tts(gender: str, audio_config):
    """First Sarvam speaker for the gender that the factory accepts; falls back down the list."""
    from api.services.pipecat.service_factory import create_tts_service

    last: Exception | None = None
    for voice in voice_candidates(gender):
        try:
            cfg = demo_model_configuration(voice)
            return cfg, create_tts_service(cfg, audio_config)
        except Exception as exc:  # noqa: BLE001
            last = exc
            logger.warning("demo voice {} unavailable, trying next", voice)
    raise RuntimeError("No demo voice is available") from last


async def run_browser_demo(webrtc_connection, demo: LiveDemo, persona: str) -> None:
    from pipecat.transports.base_transport import TransportParams
    from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport

    from api.enums import WorkflowRunMode
    from api.services.pipecat.audio_config import create_audio_config

    audio_config = create_audio_config(WorkflowRunMode.SMALLWEBRTC.value)
    transport = SmallWebRTCTransport(
        webrtc_connection=webrtc_connection,
        params=TransportParams(
            audio_in_enabled=True, audio_out_enabled=True,
            audio_in_sample_rate=audio_config.transport_in_sample_rate,
            audio_out_sample_rate=audio_config.transport_out_sample_rate,
        ),
    )
    await run_demo_pipeline(transport, audio_config, demo, persona)


async def run_demo_pipeline(transport, audio_config, demo: LiveDemo, persona: str) -> None:
    """Transport-agnostic demo loop: browser WebRTC and the carrier media stream share it."""
    from pipecat.frames.frames import EndFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair

    from api.services.pipecat.service_factory import create_llm_service, create_stt_service

    user_config, tts = build_tts(demo.voice_gender, audio_config)
    stt = create_stt_service(user_config, audio_config)
    llm = create_llm_service(user_config)
    context = LLMContext([{"role": "system", "content": prompt.build_system_prompt(persona)}])
    user_agg, assistant_agg = LLMContextAggregatorPair(context)
    turns = DemoTurnProcessor(demo, persona)
    probe = DemoLatencyProbe(turns)
    pipeline = Pipeline([
        transport.input(), stt, user_agg, turns, llm, probe, tts, transport.output(), assistant_agg,
    ])
    task = PipelineTask(pipeline, params=PipelineParams(enable_metrics=False))

    async def wrapup():
        await task.queue_frames([TTSSpeakFrame(prompt.closing_line(persona))])

    async def hangup():
        await task.queue_frames([EndFrame()])

    demo_clock = clock.DemoClock(wrapup, hangup)
    demo._clock_task = asyncio.create_task(demo_clock.run())

    async def tick():
        while not demo.ended:
            await demo.publish_telemetry()
            await asyncio.sleep(1)

    ticker = asyncio.create_task(tick())

    @transport.event_handler("on_client_disconnected")
    async def _disconnected(_t, _c):  # noqa: ANN001
        await task.cancel()

    try:
        await PipelineRunner(handle_sigint=False).run(task)
    finally:
        ticker.cancel()
        await demo.end()
