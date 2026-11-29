"""M2R-1 路由测试（总体设计 v2.2 §5.2）：必需能力 → 资源 → 配置优先级 → 实测成本；
mock 只参与开发预设，不因显存为零抢占真实生产任务。"""
from __future__ import annotations

import pytest

from inkreel.core.registry import NoPluginError, PluginSpec, Registry, route
from inkreel.plugins.catalog import CATALOG, MOCK_IDS, register_mock_plugins
from inkreel.plugins.mock import MockImage


def _spec(pid: str, vram: float = 8, features: tuple[str, ...] = (), dev_only: bool = False) -> PluginSpec:
    return PluginSpec(pid, "image.anime", "1", vram, "apache", MockImage, features=features, dev_only=dev_only)


def test_required_features_filter_before_vram():
    specs = [_spec("low-vram", 4, ("seed",)), _spec("multi-ref", 16, ("seed", "multi_reference"))]
    chosen = route(specs, "image.anime", required_features=("multi_reference",))
    assert chosen.id == "multi-ref"


def test_missing_feature_error_names_it():
    specs = [_spec("a", 4, ("seed",))]
    with pytest.raises(NoPluginError) as ei:
        route(specs, "image.anime", required_features=("first_last_frame",))
    msg = str(ei.value)
    assert "first_last_frame" in msg and "a" in msg


def test_dev_only_excluded_in_production():
    specs = [_spec("mock-image", 0, dev_only=True), _spec("real-image", 8)]
    assert route(specs, "image.anime", allow_dev=False).id == "real-image"
    assert route(specs, "image.anime", allow_dev=True).id == "mock-image"  # 开发预设显存为零可用
    with pytest.raises(NoPluginError) as ei:
        route([_spec("mock-image", 0, dev_only=True)], "image.anime", allow_dev=False)
    assert "开发预设" in str(ei.value)


def test_priority_before_vram():
    specs = [_spec("cheap", 4), _spec("preferred", 24)]
    chosen = route(specs, "image.anime", priorities={"preferred": 0, "cheap": 5})
    assert chosen.id == "preferred"


def test_cost_tiebreak_after_priority():
    specs = [_spec("a", 8), _spec("b", 8)]
    chosen = route(specs, "image.anime", costs={"a": 10.0, "b": 5.0})
    assert chosen.id == "b"


def test_vram_and_license_still_filter():
    specs = [_spec("big", 24), _spec("nc", 8)]
    assert route(specs, "image.anime", max_vram=8).id == "nc"
    with pytest.raises(NoPluginError):
        route(specs, "image.anime", max_vram=8, exclude_license=("apache",))


def test_catalog_mocks_are_dev_only():
    for pid in MOCK_IDS:
        assert CATALOG[pid].dev_only is True
    for pid, spec in CATALOG.items():
        if pid not in MOCK_IDS:
            assert spec.dev_only is False


def test_registry_production_rejects_mocks():
    reg = Registry(allow_dev=False)
    register_mock_plugins(reg)
    with pytest.raises(NoPluginError):
        reg.resolve("llm")


def test_registry_development_resolves_mocks():
    reg = Registry()
    register_mock_plugins(reg)
    assert reg.resolve("llm").plugin_id == "mock-llm"


def test_features_declared_in_manifest():
    m = MockImage().manifest()
    assert "seed" in m["features"]
    assert m["dev_only"] is True


def test_real_plugin_declares_seed_feature():
    assert "seed" in CATALOG["comfyui-image"].features
    assert "seed" in CATALOG["sdcpp-image"].features