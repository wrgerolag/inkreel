"""M2R-3 资产领域验收：evolve_asset 创建新版本，affect_set 计算失效集。

AC-02 局部修订：只改单个目标时失效集可确定。
AC-04 资产版本化：AssetRevision revision+1，不可变字段拒绝。
AC-07 失效传播：消费过旧版本的产物在失效集中，未消费或已更新的不在。
"""
from __future__ import annotations

import pytest

from inkreel.core.domain import AssetRevision, evolve_asset, affect_set, new_id
from inkreel.core.registry import Registry
from inkreel.core.session import ProjectSession
from inkreel.core.store import ArtifactStore
from inkreel.plugins.mock import register_all


def _session(tmp_path, pid="p1", mode="comic"):
    reg = Registry()
    register_all(reg)
    store = ArtifactStore(tmp_path / "artifacts")
    return ProjectSession(pid, "第一章 雪夜。少年阿灯提灯独行。", mode, reg, store), reg


# --- domain.py 单测 ---


def test_evolve_asset_bumps_revision():
    asset = AssetRevision(asset_id="asset-abc", revision=1, kind="character", name="阿灯", style="水墨")
    evolved = evolve_asset(asset, style="工笔")
    assert evolved.revision == 2
    assert evolved.asset_id == "asset-abc"
    assert evolved.kind == "character"
    assert evolved.name == "阿灯"
    assert evolved.style == "工笔"
    assert evolved.origin_asset_id == "asset-abc"


def test_evolve_asset_rejects_immutable_fields():
    asset = AssetRevision(asset_id="asset-abc", revision=1, kind="character")
    with pytest.raises(ValueError, match="不允许"):
        evolve_asset(asset, kind="scene")
    with pytest.raises(ValueError, match="不允许"):
        evolve_asset(asset, asset_id="other")


def test_evolve_asset_multiple_fields():
    asset = AssetRevision(asset_id="asset-x", revision=3, kind="character", name="守灯人", outfit_state="旧袍")
    evolved = evolve_asset(asset, name="守灯人·觉醒", outfit_state="金甲", reference_images=("ref1.png",))
    assert evolved.revision == 4
    assert evolved.name == "守灯人·觉醒"
    assert evolved.outfit_state == "金甲"
    assert evolved.reference_images == ("ref1.png",)


def test_affect_set_finds_consumers():
    asset_ref = "asset-abc@1"
    consumers = {"art-1", "art-2", "art-3"}
    # art-1 and art-3 still point to old ref, art-2 has been updated
    def current_ref(art_id):
        if art_id == "art-2":
            return "asset-abc@2"
        return asset_ref

    stale = affect_set(consumers, asset_ref, current_ref)
    assert stale == frozenset({"art-1", "art-3"})


def test_affect_set_empty_when_no_consumers():
    stale = affect_set([], "asset-abc@1", lambda x: "asset-abc@1")
    assert stale == frozenset()


def test_affect_set_empty_when_all_updated():
    consumers = {"art-1", "art-2"}
    def current_ref(art_id):
        return "asset-abc@2"

    stale = affect_set(consumers, "asset-abc@1", current_ref)
    assert stale == frozenset()


# --- 会话层验收 ---


def test_session_generates_assets_at_s4(tmp_path):
    s, reg = _session(tmp_path)
    for _ in range(4):  # S0/S1/S2/S3 lock
        s.run_current()
        s.lock()
    s.run_current()  # S4 -> preview (assets)
    assets = s.context.get("assets", [])
    assert len(assets) >= 1
    assert all(isinstance(a, AssetRevision) for a in assets)
    assert any(a.name == "阿灯" for a in assets)
    s.close()


def test_session_evolve_asset_updates_context(tmp_path):
    s, reg = _session(tmp_path)
    for _ in range(5):  # S0/S1/S2/S3/S4 lock
        s.run_current()
        s.lock()
    assets_before = s.context.get("assets", [])
    assert len(assets_before) >= 1

    target_id = assets_before[0].asset_id
    result = s.evolve_asset(target_id, style="赛博朋克")
    assert result["asset"]["revision"] == 2
    assert result["asset"]["asset_id"] == target_id

    assets_after = s.context.get("assets", [])
    target_after = next(a for a in assets_after if a.asset_id == target_id)
    assert target_after.revision == 2
    assert target_after.style == "赛博朋克"
    s.close()


def test_session_evolve_asset_unknown_raises(tmp_path):
    s, reg = _session(tmp_path)
    for _ in range(5):
        s.run_current()
        s.lock()
    with pytest.raises(ValueError, match="不存在"):
        s.evolve_asset("asset-nonexistent", style="x")
    s.close()


def test_session_affect_set_empty_before_s5(tmp_path):
    s, reg = _session(tmp_path)
    for _ in range(5):  # S0-S4 lock
        s.run_current()
        s.lock()
    # No panels yet (S5 not run), so affect_set should be empty
    assets = s.context.get("assets", [])
    stale = s.affect_set(assets[0].asset_id)
    assert stale == frozenset()
    s.close()


def test_session_snapshot_includes_assets(tmp_path):
    s, reg = _session(tmp_path)
    for _ in range(5):
        s.run_current()
        s.lock()
    snap = s.snapshot()
    assert "assets" in snap["preview"]
    assert len(snap["preview"]["assets"]) >= 1
    assert snap["preview"]["assets"][0]["asset_id"].startswith("asset-")
    s.close()
