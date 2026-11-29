"""统一契约自检（候选 1）：对 catalog 中每个插件参数化跑同一套自描述断言。

模型迭代后新增插件只要登记进 catalog，就自动纳入这套契约 harness——
证明任何可注册插件都满足 Adapter 自描述边界（内核据此路由，不认模型名）。
活方法的行为契约：mock 见 test_contract.py，真引擎骨架见 test_real_plugins.py（假 transport）。
"""
from __future__ import annotations

import pytest

from inkreel.plugins.catalog import CATALOG


@pytest.mark.parametrize("plugin_id", sorted(CATALOG))
def test_catalog_plugin_self_description(plugin_id):
    spec = CATALOG[plugin_id]
    adapter = spec.factory()
    assert adapter.plugin_id == plugin_id
    assert adapter.capability == spec.capability
    m = adapter.manifest()
    for key in ("plugin_id", "plugin_version", "capability", "vram_gb", "license"):
        assert key in m
    assert m["plugin_id"] == plugin_id
    assert m["capability"] == spec.capability
    assert m["vram_gb"] == spec.vram_gb
    assert m["license"] == spec.license
    assert m["plugin_version"] == spec.version