"""Speech stack factory: Sarvam realtime STT + Bulbul v3 streaming TTS (production),
or faster-whisper + Piper (explicit ``SPEECH_PROVIDER=local``, development only).

There is deliberately no silent fallback from Sarvam to a local model: a missing key
raises ``SpeechConfigError`` so the call is rejected with a clear log line instead of
quietly degrading Tamil recognition.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional, get_args

logger = logging.getLogger("zcloud_ai_telecaller.speech")

DEFAULT_STT_MODEL = "saaras:v3-realtime"
DEFAULT_TTS_MODEL = "bulbul:v3"
DEFAULT_SPEAKER = "shreya"


class SpeechConfigError(RuntimeError):
    """Raised when the configured speech provider cannot be built (e.g. missing API key)."""


def sarvam_language(voice_language: Optional[str]) -> str:
    """Maps a tenant voice-language setting to a Sarvam BCP-47 code.

    Tamil, Thanglish (Tamil-English code mixing) and English are the first-class cases.
    """
    lang = (voice_language or "").strip().lower().replace("_", "-")
    if not lang or lang.startswith("en") or lang in ("english",):
        return "en-IN"
    if lang.startswith("ta") or lang in ("thanglish", "tanglish", "tamil"):
        return "ta-IN"
    mapping = {
        "hi": "hi-IN", "te": "te-IN", "ml": "ml-IN", "kn": "kn-IN",
        "mr": "mr-IN", "bn": "bn-IN", "gu": "gu-IN", "pa": "pa-IN",
    }
    return mapping.get(lang.split("-")[0], "en-IN")


def is_code_mixed(voice_language: Optional[str]) -> bool:
    lang = (voice_language or "").strip().lower()
    return lang.startswith("ta") or lang in ("thanglish", "tanglish", "tamil")


def valid_speakers() -> frozenset[str]:
    try:
        from livekit.plugins.sarvam.models import SarvamTTSSpeakers

        return frozenset(get_args(SarvamTTSSpeakers))
    except Exception:  # plugin layout changed; accept whatever the tenant configured
        return frozenset()


def resolve_speaker(voice_id: Optional[str], default: str = DEFAULT_SPEAKER) -> str:
    """Tenant voice id if it is a real Bulbul speaker, else the platform default.
    (Old rows hold Piper ids like ``en_US-lessac-medium`` or model names, which are not speakers.)"""
    candidate = (voice_id or "").strip().lower()
    speakers = valid_speakers()
    if candidate and (not speakers or candidate in speakers):
        return candidate
    return default


def build_sarvam_stt(
    *,
    api_key: str,
    voice_language: Optional[str],
    model: str = DEFAULT_STT_MODEL,
    mode: Optional[str] = None,
) -> Any:
    from livekit.plugins import sarvam

    stt_mode = mode or ("codemix" if is_code_mixed(voice_language) else "transcribe")
    return sarvam.STTRealtime(
        language=sarvam_language(voice_language),
        model=model,
        mode=stt_mode,
        endpointing="vad",
        api_key=api_key,
    )


def build_sarvam_tts(
    *,
    api_key: str,
    voice_language: Optional[str],
    voice_id: Optional[str] = None,
    model: str = DEFAULT_TTS_MODEL,
    default_speaker: str = DEFAULT_SPEAKER,
) -> Any:
    from livekit.plugins import sarvam

    return sarvam.TTS(
        target_language_code=sarvam_language(voice_language),
        model=model,
        speaker=resolve_speaker(voice_id, default_speaker),
        api_key=api_key,
    )


def build_speech_stack(
    *,
    provider: Optional[str],
    voice_language: Optional[str],
    voice_id: Optional[str],
    sarvam_api_key: Optional[str],
    stt_model: str = DEFAULT_STT_MODEL,
    stt_mode: Optional[str] = None,
    tts_model: str = DEFAULT_TTS_MODEL,
    default_speaker: str = DEFAULT_SPEAKER,
) -> tuple[Any, Any]:
    """Returns ``(stt, tts)`` for the Sarvam provider. Raises ``SpeechConfigError`` without a key."""
    chosen = (provider or "sarvam").strip().lower()
    if chosen != "sarvam":
        raise SpeechConfigError(f"build_speech_stack only builds the sarvam stack (got '{chosen}')")
    key = sarvam_api_key or os.environ.get("SARVAM_API_KEY")
    if not key:
        raise SpeechConfigError(
            "SARVAM_API_KEY is not configured (neither tenant BYOK nor environment). "
            "Set it, or set SPEECH_PROVIDER=local for development."
        )
    stt = build_sarvam_stt(api_key=key, voice_language=voice_language, model=stt_model, mode=stt_mode)
    tts = build_sarvam_tts(
        api_key=key,
        voice_language=voice_language,
        voice_id=voice_id,
        model=tts_model,
        default_speaker=default_speaker,
    )
    logger.info(
        "Sarvam speech stack ready: stt=%s lang=%s, tts=%s speaker=%s",
        stt_model,
        sarvam_language(voice_language),
        tts_model,
        resolve_speaker(voice_id, default_speaker),
    )
    return stt, tts
