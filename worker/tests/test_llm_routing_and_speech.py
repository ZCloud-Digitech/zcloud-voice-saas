"""Gemini tier routing and Sarvam speech stack configuration."""

from types import SimpleNamespace

import pytest
from livekit.agents.llm import ChatContext

from zcloud_ai_telecaller.llm_provider import (
    COMPLEX_GEMINI_TEXT_MODEL,
    DEFAULT_GEMINI_TEXT_MODEL,
    TieredGeminiLLM,
    create_llm_provider,
    needs_complex_model,
    resolve_text_model,
)
from zcloud_ai_telecaller.speech import (
    SpeechConfigError,
    build_speech_stack,
    resolve_speaker,
    sarvam_language,
)


def test_primary_and_complex_models_are_the_2026_gemini_tiers():
    assert DEFAULT_GEMINI_TEXT_MODEL == "gemini-3.5-flash-lite"
    assert COMPLEX_GEMINI_TEXT_MODEL == "gemini-3.8-flash"


@pytest.mark.parametrize("legacy", ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-1.5-flash", "", None])
def test_legacy_models_map_to_the_primary_model(legacy):
    assert resolve_text_model(legacy) == "gemini-3.5-flash-lite"
    assert resolve_text_model(legacy, "custom-primary") == "custom-primary"


def test_current_models_are_kept():
    assert resolve_text_model("gemini-3.8-flash") == "gemini-3.8-flash"


def _ctx_with_user(text: str) -> ChatContext:
    ctx = ChatContext.empty()
    ctx.add_message(role="user", content=text)
    return ctx


def test_ordinary_turns_use_flash_lite_and_tool_turns_use_3_8_flash():
    tools = [object()]
    assert not needs_complex_model(_ctx_with_user("what is your clinic name"), tools)
    assert needs_complex_model(_ctx_with_user("I want to book an appointment tomorrow"), tools)
    assert needs_complex_model(_ctx_with_user("please cancel my appointment"), tools)
    assert needs_complex_model(_ctx_with_user("enakku dental cleaning appointment book pannanum"), tools)
    # Without tools there is nothing complex to do
    assert not needs_complex_model(_ctx_with_user("book an appointment"), None)


def test_tiered_llm_selects_the_right_child():
    llm = create_llm_provider(ai_mode="CLOUD_AI", api_key="k")
    assert isinstance(llm, TieredGeminiLLM)
    tools = [object()]
    assert llm.select(_ctx_with_user("hello there"), tools) is llm.fast
    assert llm.select(_ctx_with_user("reschedule my appointment"), tools) is llm.strong


def test_tool_result_turn_uses_the_stronger_model():
    from livekit.agents.llm import FunctionCallOutput

    ctx = _ctx_with_user("hello")
    ctx.insert(FunctionCallOutput(call_id="c1", name="check_clinic_availability", output="10:00, 11:00", is_error=False))
    assert needs_complex_model(ctx, [object()])


def test_no_hardcoded_gemini_2_5_flash_left_in_worker_source():
    import pathlib

    src = pathlib.Path(__file__).resolve().parents[1] / "src"
    hits = []
    for path in src.rglob("*.py"):
        for n, line in enumerate(path.read_text(encoding="utf8").splitlines(), 1):
            # llm_provider.py lists the retired ids on purpose, to map them away
            if "gemini-2.5-flash" in line and path.name != "llm_provider.py":
                hits.append(f"{path.name}:{n}")
    assert hits == []


@pytest.mark.parametrize(
    "voice,expected",
    [("en-US", "en-IN"), ("en-IN", "en-IN"), ("ta-IN", "ta-IN"), ("thanglish", "ta-IN"), ("Tamil", "ta-IN"), ("hi", "hi-IN"), (None, "en-IN")],
)
def test_sarvam_language_mapping(voice, expected):
    assert sarvam_language(voice) == expected


def test_invalid_voice_ids_fall_back_to_a_real_bulbul_speaker():
    assert resolve_speaker("en_US-lessac-medium") == "shreya"  # old Piper id
    assert resolve_speaker("bulbul:v4-flash") == "shreya"  # model name stored as voice id
    assert resolve_speaker("Priya") == "priya"


def test_sarvam_stack_is_realtime_stt_plus_streaming_bulbul_v3():
    from livekit.plugins import sarvam

    stt, tts = build_speech_stack(
        provider="sarvam", voice_language="thanglish", voice_id="kavya", sarvam_api_key="k"
    )
    assert isinstance(stt, sarvam.STTRealtime) and stt.model == "saaras:v3-realtime"
    assert stt._opts.language == "ta-IN" and stt._opts.mode == "codemix" and stt._opts.endpointing == "vad"
    assert isinstance(tts, sarvam.TTS) and tts.model == "bulbul:v3"
    assert tts._opts.target_language_code == "ta-IN" and tts._opts.speaker == "kavya"
    assert stt.capabilities.streaming and tts.capabilities.streaming


def test_english_calls_use_plain_transcribe_mode():
    stt, tts = build_speech_stack(provider="sarvam", voice_language="en-IN", voice_id=None, sarvam_api_key="k")
    assert stt._opts.language == "en-IN" and stt._opts.mode == "transcribe"
    assert tts._opts.target_language_code == "en-IN"


def test_missing_sarvam_key_raises_instead_of_silently_degrading(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    with pytest.raises(SpeechConfigError):
        build_speech_stack(provider="sarvam", voice_language="ta-IN", voice_id=None, sarvam_api_key=None)


def test_gemini_provider_includes_verified_fallback_models():
    from livekit.agents.llm.fallback_adapter import FallbackAdapter

    llm = create_llm_provider(ai_mode="CLOUD_AI", model="gemini-3.5-flash-lite", complex_model="gemini-3.8-flash", api_key="k")
    assert isinstance(llm, TieredGeminiLLM)
    assert isinstance(llm.fast, FallbackAdapter)
    assert isinstance(llm.strong, FallbackAdapter)
    assert [inst.model for inst in llm.fast._llm_instances] == ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash"]
    assert [inst.model for inst in llm.strong._llm_instances] == ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
