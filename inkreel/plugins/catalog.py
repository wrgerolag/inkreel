from __future__ import annotations

from dataclasses import replace
from functools import partial

from inkreel.core.registry import PluginSpec, Registry
from inkreel.plugins.comfyui import ComfyUIImage
from inkreel.plugins.ffmpeg import FFmpegVideo
from inkreel.plugins.gpt_sovits import GPTSoVITSTTS
from inkreel.plugins.mock import MockImage, MockLLM, MockTTS, MockTypesetter, MockVideo
from inkreel.plugins.ollama import OllamaLLM
from inkreel.plugins.sdcpp import SdCppImage

_CLASSES = (MockLLM, MockImage, MockTTS, MockTypesetter, MockVideo,
            OllamaLLM, ComfyUIImage, SdCppImage, FFmpegVideo, GPTSoVITSTTS)
CATALOG = {
    cls.plugin_id: PluginSpec(cls.plugin_id, cls.capability, cls.plugin_version,
                              cls.vram_gb, cls.license, cls,
                              features=cls.features, dev_only=cls.dev_only)
    for cls in _CLASSES
}
MOCK_IDS = [cls.plugin_id for cls in _CLASSES if cls.license == "mock"]


def register_ids(reg: Registry, ids: list[str], options: dict | None = None) -> None:
    specs = [CATALOG[plugin_id] for plugin_id in ids]
    for spec in specs:
        kwargs = (options or {}).get(spec.id, {})
        reg.register(replace(spec, factory=partial(spec.factory, **kwargs)) if kwargs else spec)


def register_mock_plugins(reg: Registry) -> None:
    register_ids(reg, MOCK_IDS)
