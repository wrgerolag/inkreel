from __future__ import annotations

import io
import wave

from inkreel.adapters.base import TTSAdapter
from inkreel.plugins._transport import BackendUnavailableError, post


def build_tts_payload(text: str, voice: str) -> dict:
    return {"text": text, "voice": voice, "text_lang": "zh", "media_type": "wav", "streaming_mode": False}


def wav_duration(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            return wav.getnframes() / wav.getframerate()
    except (wave.Error, EOFError) as e:
        raise ValueError("音频不是有效的 PCM WAV") from e


class GPTSoVITSTTS(TTSAdapter):
    plugin_id = "gpt-sovits-tts"
    plugin_version = "0.1"
    vram_gb = 4.0
    license = "model-dependent"

    def __init__(self, base_url="http://127.0.0.1:9880", voices=None, transport=None):
        self.base_url = base_url.rstrip("/")
        self.voices = voices or {}
        self.transport = transport or post
        self._injected_transport = transport is not None

    def synthesize(self, text: str, voice: str) -> bytes:
        payload = build_tts_payload(text, voice)
        if not self._injected_transport and voice not in self.voices:
            raise BackendUnavailableError("尚未配置音色参考音频与参考文本")
        payload.update(self.voices.get(voice, {}))
        return self.transport(self.base_url + "/tts", payload)

    def dry_run_duration(self, text: str, voice: str) -> float:
        return wav_duration(self.synthesize(text, voice))
