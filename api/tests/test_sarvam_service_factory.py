from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pipecat.services.sarvam.llm import SarvamLLMService as RealSarvamLLMService
from pipecat.transcriptions.language import Language

from api.services.configuration.registry import (
    SarvamLLMConfiguration,
    SarvamTTSConfiguration,
    ServiceProviders,
)
from api.services.pipecat.audio_config import AudioConfig
from api.services.pipecat.service_factory import (
    create_llm_service,
    create_llm_service_from_provider,
    create_stt_service,
    create_tts_service,
)


class TestSarvamLLMConfiguration:
    def test_default_values(self):
        config = SarvamLLMConfiguration(api_key="test-key")
        assert config.provider == ServiceProviders.SARVAM
        assert config.model == "sarvam-105b-conversations"
        assert config.base_url == "https://api.sarvam.ai/v1"
        assert config.temperature == 0.5

    def test_custom_model(self):
        # allow_custom_input is set, so a model outside the catalog is accepted
        # here and validated by the service instead.
        config = SarvamLLMConfiguration(api_key="test-key", model="sarvam-future")
        assert config.model == "sarvam-future"


class TestSarvamLLMServiceFactory:
    def test_create_sarvam_llm_service(self):
        with patch(
            "api.services.pipecat.service_factory.SarvamLLMService"
        ) as mock_service:
            mock_service.Settings = RealSarvamLLMService.Settings
            create_llm_service_from_provider(
                provider=ServiceProviders.SARVAM.value,
                model="sarvam-105b-conversations",
                api_key="test-key",
            )

        assert mock_service.call_count == 1
        kwargs = mock_service.call_args.kwargs
        assert kwargs["api_key"] == "test-key"
        assert kwargs["settings"].model == "sarvam-105b-conversations"
        assert kwargs["settings"].temperature == 0.5
        assert kwargs["base_url"] == "https://api.sarvam.ai/v1"

    def test_real_sarvam_llm_service_instantiation(self):
        service = create_llm_service_from_provider(
            provider=ServiceProviders.SARVAM.value,
            model="sarvam-105b-conversations",
            api_key="test-key",
        )
        assert isinstance(service, RealSarvamLLMService)
        assert service._settings.model == "sarvam-105b-conversations"
        assert str(service._client.base_url).rstrip("/") == "https://api.sarvam.ai/v1"

    def test_real_sarvam_llm_service_instantiation_with_custom_base_url(self):
        service = create_llm_service_from_provider(
            provider=ServiceProviders.SARVAM.value,
            model="sarvam-105b-conversations",
            api_key="test-key",
            base_url="https://custom.sarvam.ai/v1",
        )
        assert isinstance(service, RealSarvamLLMService)
        assert (
            str(service._client.base_url).rstrip("/") == "https://custom.sarvam.ai/v1"
        )

    def test_create_sarvam_llm_service_passes_base_url(self):
        with patch(
            "api.services.pipecat.service_factory.SarvamLLMService"
        ) as mock_service:
            mock_service.Settings = RealSarvamLLMService.Settings
            create_llm_service_from_provider(
                provider=ServiceProviders.SARVAM.value,
                model="sarvam-105b",
                api_key="test-key",
                base_url="https://api.sarvam.ai/v1",
            )

        kwargs = mock_service.call_args.kwargs
        assert kwargs["base_url"] == "https://api.sarvam.ai/v1"

    def test_create_sarvam_llm_service_passes_user_temperature(self):
        with patch(
            "api.services.pipecat.service_factory.SarvamLLMService"
        ) as mock_service:
            mock_service.Settings = RealSarvamLLMService.Settings
            create_llm_service_from_provider(
                provider=ServiceProviders.SARVAM.value,
                model="sarvam-105b-conversations",
                api_key="test-key",
                temperature=0.8,
            )

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].temperature == 0.8

    def test_create_llm_service_extracts_sarvam_config(self):
        user_config = SimpleNamespace(
            llm=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                model="sarvam-105b-conversations",
                api_key="test-key",
                base_url="https://api.sarvam.ai/v1",
                temperature=0.7,
            )
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamLLMService"
        ) as mock_service:
            mock_service.Settings = RealSarvamLLMService.Settings
            create_llm_service(user_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["base_url"] == "https://api.sarvam.ai/v1"
        assert kwargs["settings"].temperature == 0.7


class TestSarvamSTTServiceFactory:
    @pytest.mark.parametrize(
        "input_language,expected_language",
        [
            ("unknown", None),
            (None, None),
            ("hi-IN", Language.HI_IN),
            ("ne-IN", "ne-IN"),
        ],
    )
    def test_stt_language_mapping(self, input_language, expected_language):
        user_config = SimpleNamespace(
            stt=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                model="saaras:v3",
                api_key="test-key",
                language=input_language,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamSTTService"
        ) as mock_service:
            create_stt_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].language == expected_language


class TestSarvamTTSServiceFactory:
    def test_sarvam_tts_configuration_defaults(self):
        config = SarvamTTSConfiguration(api_key="test-key")

        assert config.provider == ServiceProviders.SARVAM
        assert config.model == "bulbul:v3"
        assert config.voice == "shubh"
        assert config.language == "hi-IN"
        assert config.speed == 1.0

    def test_sarvam_tts_configuration_defaults_for_v3(self):
        config = SarvamTTSConfiguration(api_key="test-key", model="bulbul:v3")
        assert config.model == "bulbul:v3"
        assert config.voice == "shubh"

        config_empty = SarvamTTSConfiguration(
            api_key="test-key", model="bulbul:v3", voice=""
        )
        assert config_empty.model == "bulbul:v3"
        assert config_empty.voice == "shubh"

        validated = SarvamTTSConfiguration.model_validate(
            {"api_key": "test-key", "model": "bulbul:v3"}
        )
        assert validated.model == "bulbul:v3"
        assert validated.voice == "shubh"

    def test_sarvam_tts_voice_schema_allows_custom_model_specific_options(self):
        voice_schema = SarvamTTSConfiguration.model_json_schema()["properties"]["voice"]

        assert voice_schema["allow_custom_input"] is True
        assert voice_schema["voice_catalog"] == "dropdown"
        assert voice_schema["reset_on_change"] == ["model"]
        assert "bulbul:v4-flash" in voice_schema["model_options"]
        assert "bulbul:v3" in voice_schema["model_options"]
        assert "bulbul:v2" not in voice_schema["model_options"]

    def test_create_sarvam_tts_service_maps_speed_to_pace(self):
        user_config = SimpleNamespace(
            tts=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                api_key="test-key",
                model="bulbul:v4-flash",
                voice="shubh_enhi_ads",
                language="hi-IN",
                speed=1.25,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamTTSService"
        ) as mock_service:
            create_tts_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["api_key"] == "test-key"
        assert kwargs["settings"].model == "bulbul:v4-flash"
        assert kwargs["settings"].voice == "shubh_enhi_ads"
        assert kwargs["settings"].language == Language.HI
        assert kwargs["settings"].pace == 1.25

    def test_create_sarvam_tts_service_normalizes_custom_voice_id(self):
        user_config = SimpleNamespace(
            tts=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                api_key="test-key",
                model="bulbul:v3",
                voice=" Rehan ",
                language="hi-IN",
                speed=1.0,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamTTSService"
        ) as mock_service:
            create_tts_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].voice == "rehan"

    def test_create_sarvam_tts_service_defaults_blank_voice_id(self):
        user_config = SimpleNamespace(
            tts=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                api_key="test-key",
                model=None,
                voice="   ",
                language="hi-IN",
                speed=1.0,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamTTSService"
        ) as mock_service:
            create_tts_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].model == "bulbul:v3"
        assert kwargs["settings"].voice == "shubh"

    def test_create_sarvam_tts_service_defaults_blank_voice_id_for_v4_flash(self):
        user_config = SimpleNamespace(
            tts=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                api_key="test-key",
                model="bulbul:v4-flash",
                voice="   ",
                language="hi-IN",
                speed=1.0,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamTTSService"
        ) as mock_service:
            create_tts_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].model == "bulbul:v4-flash"
        assert kwargs["settings"].voice == "shubh_enhi_ads"

    def test_create_sarvam_tts_service_defaults_blank_voice_id_for_v3(self):
        user_config = SimpleNamespace(
            tts=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                api_key="test-key",
                model="bulbul:v3",
                voice="",
                language="hi-IN",
                speed=1.0,
            )
        )
        audio_config = AudioConfig(
            transport_in_sample_rate=16000, transport_out_sample_rate=16000
        )

        with patch(
            "api.services.pipecat.service_factory.SarvamTTSService"
        ) as mock_service:
            create_tts_service(user_config, audio_config)

        kwargs = mock_service.call_args.kwargs
        assert kwargs["settings"].model == "bulbul:v3"
        assert kwargs["settings"].voice == "shubh"


class TestZCloudVoiceSarvamRealtimeSTT:
    """saaras:v3-realtime (Tamil / Thanglish / English) uses Sarvam's realtime websocket."""

    def test_realtime_model_is_offered_in_the_dropdown(self):
        from api.services.configuration.registry import SarvamSTTConfiguration

        schema = SarvamSTTConfiguration.model_json_schema()["properties"]
        assert "saaras:v3-realtime" in schema["model"]["examples"]
        languages = schema["language"]["model_options"]["saaras:v3-realtime"]
        assert {"ta-IN", "en-IN", "unknown"} <= set(languages)

    @pytest.mark.parametrize(
        "input_language,expected_language",
        [("unknown", None), ("ta-IN", Language.TA_IN), ("en-IN", Language.EN_IN)],
    )
    def test_realtime_model_creates_the_realtime_service(self, input_language, expected_language):
        user_config = SimpleNamespace(
            stt=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                model="saaras:v3-realtime",
                api_key="test-key",
                language=input_language,
            )
        )
        audio_config = AudioConfig(transport_in_sample_rate=16000, transport_out_sample_rate=16000)
        with patch("api.services.pipecat.service_factory.SarvamRealtimeSTTService") as realtime, patch(
            "api.services.pipecat.service_factory.SarvamSTTService"
        ) as regular:
            create_stt_service(user_config, audio_config)

        assert regular.call_count == 0
        kwargs = realtime.call_args.kwargs
        assert kwargs["api_key"] == "test-key"
        assert kwargs["settings"].model == "saaras:v3-realtime"
        assert kwargs["settings"].language == expected_language
        assert kwargs["sample_rate"] == 16000

    def test_real_realtime_service_instantiates(self):
        user_config = SimpleNamespace(
            stt=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                model="saaras:v3-realtime",
                api_key="test-key",
                language="ta-IN",
            )
        )
        audio_config = AudioConfig(transport_in_sample_rate=16000, transport_out_sample_rate=16000)
        service = create_stt_service(user_config, audio_config)
        assert type(service).__name__ == "SarvamRealtimeSTTService"

    def test_non_realtime_models_keep_the_regular_service(self):
        user_config = SimpleNamespace(
            stt=SimpleNamespace(
                provider=ServiceProviders.SARVAM.value,
                model="saarika:v2.5",
                api_key="test-key",
                language="ta-IN",
            )
        )
        audio_config = AudioConfig(transport_in_sample_rate=16000, transport_out_sample_rate=16000)
        with patch("api.services.pipecat.service_factory.SarvamRealtimeSTTService") as realtime, patch(
            "api.services.pipecat.service_factory.SarvamSTTService"
        ) as regular:
            create_stt_service(user_config, audio_config)
        assert realtime.call_count == 0 and regular.call_count == 1


def test_google_ai_studio_defaults_to_gemini_3_5_flash_lite():
    from api.services.configuration.registry import GoogleLLMService

    config = GoogleLLMService(api_key="test-key")
    assert config.model == "gemini-3.5-flash-lite"
    examples = GoogleLLMService.model_json_schema()["properties"]["model"]["examples"]
    assert "gemini-3.5-flash-lite" in examples
