"""适配器契约测试：任何插件须满足同一接口与自描述 manifest。
模型迭代后新增插件跑同一套测试即可替换，旧插件可并存。"""
import json

import pytest

from inkreel.plugins.mock import (
    MockImage,
    MockLLM,
    MockTTS,
    MockTypesetter,
    MockVideo,
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.mark.parametrize(
    "cls,cap",
    [
        (MockLLM, "llm"),
        (MockImage, "image.anime"),
        (MockTTS, "tts"),
        (MockTypesetter, "typeset"),
        (MockVideo, "video"),
    ],
)
def test_adapter_self_description(cls, cap):
    a = cls()
    assert a.capability == cap
    assert a.plugin_id and a.plugin_version
    m = a.manifest()
    for key in ("plugin_id", "plugin_version", "capability", "vram_gb", "license"):
        assert key in m


def test_mock_llm_returns_script_and_shots():
    llm = MockLLM()
    assert isinstance(llm.complete("写剧本"), str)
    raw = llm.complete("分镜", schema={"kind": "shots"})
    shots = json.loads(raw)
    assert isinstance(shots, list) and len(shots) > 0
    assert {"id", "description", "duration"} <= set(shots[0])


def test_mock_image_generates_png():
    data = MockImage().generate("prompt", (64, 64), seed=1)
    assert isinstance(data, bytes)
    assert data[:8] == PNG_MAGIC


def test_mock_image_deterministic_by_seed():
    img = MockImage()
    assert img.generate("p", (64, 64), seed=7) == img.generate("p", (64, 64), seed=7)


def test_mock_tts_duration_is_pure_and_monotonic():
    tts = MockTTS()
    assert tts.dry_run_duration("你好", "v") == tts.dry_run_duration("你好", "v")
    assert tts.dry_run_duration("你好世界", "v") > tts.dry_run_duration("你好", "v")
    assert isinstance(tts.synthesize("你好", "v"), bytes)


def test_mock_typesetter_and_video():
    assert isinstance(MockTypesetter().layout(PNG_MAGIC, ["台词"]), bytes)
    assert isinstance(MockVideo().animate(PNG_MAGIC, 5.0, "zoompan"), bytes)
