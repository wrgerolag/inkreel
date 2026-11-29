"""插件目录与按需加载器测试（候选 1）。

catalog 登记全部插件（mock + 真引擎骨架）；register_ids 只加载配置点名的 ID。
能力路由：mock 显存 0 优先；未登记 mock 时真引擎按显存约束被选中。
换模型 = 改 catalog/配置，内核零改动。
"""
from __future__ import annotations

import pytest

from inkreel.core.registry import NoPluginError, Registry
from inkreel.plugins.catalog import CATALOG, register_ids, register_mock_plugins

MOCK_IDS = {"mock-llm", "mock-image", "mock-tts", "mock-typesetter", "mock-video"}
REAL_IDS = {"ollama-llm", "comfyui-image", "sdcpp-image", "ffmpeg-video", "gpt-sovits-tts"}


def test_catalog_covers_mock_and_real():
    assert MOCK_IDS | REAL_IDS <= set(CATALOG)


def test_register_ids_only_listed():
    reg = Registry()
    register_ids(reg, ["mock-llm", "mock-image"])
    assert {s.id for s in reg.specs()} == {"mock-llm", "mock-image"}


def test_register_mock_plugins_registers_five():
    reg = Registry()
    register_mock_plugins(reg)
    assert {s.id for s in reg.specs()} == MOCK_IDS


def test_register_ids_unknown_raises():
    with pytest.raises(KeyError):
        register_ids(Registry(), ["nonexistent-plugin"])


def test_mock_wins_when_both_registered():
    reg = Registry()
    register_ids(reg, ["mock-llm", "ollama-llm"])
    assert reg.resolve("llm", max_vram=8).plugin_id == "mock-llm"


def test_real_selected_when_mock_absent():
    reg = Registry()
    register_ids(reg, ["ollama-llm"])
    assert reg.resolve("llm", max_vram=8).plugin_id == "ollama-llm"


def test_real_excluded_by_vram_cap():
    reg = Registry()
    register_ids(reg, ["comfyui-image"])
    # 真引擎显存高于上限 → 无候选
    with pytest.raises(NoPluginError):
        reg.resolve("image.anime", max_vram=0.5)


def test_mock_register_all_delegates_to_catalog():
    from inkreel.plugins.mock import register_all

    reg = Registry()
    register_all(reg)
    assert {s.id for s in reg.specs()} == MOCK_IDS