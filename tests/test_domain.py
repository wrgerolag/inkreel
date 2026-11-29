"""M2R-1 领域模型测试（总体设计 v2.2 §2.3/§3.3/§4，AC-01）。

稳定 ID、来源引用、独立顺序版本、拆分/合并派生、旧 Shot 迁移、
整数帧时间线与导出依赖闭包。全部为纯构造/规则层断言，不依赖模型。
"""
from __future__ import annotations

import dataclasses
from fractions import Fraction

import pytest

from inkreel.core.domain import (
    AssetRevision,
    AudioSegment,
    Branch,
    ClipTimingRevision,
    ExportSnapshot,
    OrderRevision,
    PanelSpec,
    ReadingDirection,
    ShotSpec,
    SourceRef,
    StoryUnit,
    TimelineEntry,
    TimelineRevision,
    VisualVariant,
    dependency_closure,
    derive_shots,
    freeze_timeline,
    merge_panels,
    migrate_legacy_shots,
    montage,
    new_id,
    reorder,
    split_panel,
)
from inkreel.core.models import Shot


def _field_names(cls) -> set[str]:
    return {f.name for f in dataclasses.fields(cls)}


def test_new_id_unique_and_prefixed():
    ids = [new_id("panel") for _ in range(1000)]
    assert len(set(ids)) == 1000
    assert all(i.startswith("panel-") for i in ids)


def test_story_unit_has_no_video_time():
    assert not (_field_names(StoryUnit) & {"duration", "est_duration", "seconds", "time"})
    su = StoryUnit(
        id=new_id("su"),
        source=SourceRef(kind="novel_chapter", source_id="ch1", locator="0:120"),
        scene="雪巷",
        characters=["阿灯"],
        action="提灯独行",
        dialogue=["这灯……还亮着。"],
    )
    assert su.source.source_id == "ch1"


def test_panel_spec_has_no_duration_or_order():
    assert not (_field_names(PanelSpec) & {"duration", "order", "index", "sequence", "page"})
    p = PanelSpec(id=new_id("panel"), story_unit_ids=["su-1"], composition="远景")
    assert p.story_unit_ids == ["su-1"]


def test_shot_spec_references_units_and_panels():
    sh = ShotSpec(
        id=new_id("shot"),
        story_unit_ids=["su-1"],
        panel_ids=["p-1"],
        shot_size="wide",
        camera="pan",
        continuity_group="g1",
        est_duration_s=6.0,
    )
    assert sh.continuity_group == "g1"
    assert sh.est_duration_s == 6.0  # S3 估算，不是实测秒数


def _order_three() -> tuple[OrderRevision, list[PanelSpec]]:
    panels = [PanelSpec(id=new_id("panel"), composition=f"构图{i}") for i in range(3)]
    order = OrderRevision(
        id=new_id("ord"), branch=Branch.COMIC, object_ids=tuple(p.id for p in panels)
    )
    return order, panels


def test_reorder_keeps_ids_and_creates_new_order_revision():
    order, panels = _order_three()
    before = [dataclasses.asdict(p) for p in panels]
    new_order = reorder(order, [panels[2].id, panels[0].id, panels[1].id])
    assert new_order.id != order.id
    assert set(new_order.object_ids) == set(order.object_ids)
    assert new_order.branch == order.branch
    assert [dataclasses.asdict(p) for p in panels] == before  # 对象内容版本不变


def test_reorder_identical_returns_same_revision():
    order, panels = _order_three()
    assert reorder(order, list(order.object_ids)) is order


def test_reorder_rejects_add_or_remove():
    order, panels = _order_three()
    with pytest.raises(ValueError):
        reorder(order, [panels[0].id, panels[1].id])
    with pytest.raises(ValueError):
        reorder(order, list(order.object_ids) + ["extra"])


def test_split_panel_lineage():
    panel = PanelSpec(id=new_id("panel"), story_unit_ids=["su-1"], composition="整格")
    parts = split_panel(panel, 2)
    assert len(parts) == 2
    assert all(p.id != panel.id for p in parts)
    assert parts[0].id != parts[1].id
    assert all(p.origin_ids == [panel.id] for p in parts)
    assert panel.origin_ids == []  # 原对象不被改写


def test_merge_panels_lineage_and_unit_dedup():
    panels = [
        PanelSpec(id=new_id("panel"), story_unit_ids=["su-1", "su-2"]),
        PanelSpec(id=new_id("panel"), story_unit_ids=["su-2", "su-3"]),
        PanelSpec(id=new_id("panel"), story_unit_ids=["su-3"]),
    ]
    merged = merge_panels(panels)
    assert merged.id not in {p.id for p in panels}
    assert merged.origin_ids == [p.id for p in panels]
    assert merged.story_unit_ids == ["su-1", "su-2", "su-3"]  # 去重保序


def test_derive_shots_from_panel_ac01():
    panel = PanelSpec(id=new_id("panel"), story_unit_ids=["su-1"])
    shots = derive_shots(panel, 2)
    assert len(shots) == 2
    assert all(s.id != panel.id for s in shots)
    assert all(s.panel_ids == [panel.id] for s in shots)
    assert all(s.origin_ids == [panel.id] for s in shots)
    assert all(s.story_unit_ids == ["su-1"] for s in shots)


def test_montage_from_panels_ac01():
    panels = [PanelSpec(id=new_id("panel"), story_unit_ids=[f"su-{i}"]) for i in range(3)]
    shot = montage(panels)
    assert shot.panel_ids == [p.id for p in panels]
    assert shot.origin_ids == [p.id for p in panels]
    assert shot.story_unit_ids == ["su-0", "su-1", "su-2"]


def _legacy_shots() -> list[Shot]:
    return [
        Shot(id="sh1", description="雪巷远景", scene_id="sc1", dialogue=["台词一"], duration=0.0, characters=["阿灯"]),
        Shot(id="sh2", description="纸灯特写", scene_id="sc1", duration=0.0),
    ]


def test_migrate_comic_branch():
    legacy = _legacy_shots()
    out = migrate_legacy_shots(legacy, Branch.COMIC)
    assert not out.read_only
    assert len(out.panels) == 2 and len(out.story_units) == 2
    assert [p.origin_ids for p in out.panels] == [["sh1"], ["sh2"]]
    assert all(p.id not in {"sh1", "sh2"} for p in out.panels)
    assert out.order is not None and out.order.branch == Branch.COMIC
    assert out.order.object_ids == tuple(p.id for p in out.panels)
    assert out.shots == []


def test_migrate_video_branch():
    legacy = [Shot(id="sh1", description="雪巷远景", duration=6.0), Shot(id="sh2", description="特写", duration=4.5)]
    out = migrate_legacy_shots(legacy, Branch.VIDEO)
    assert not out.read_only
    assert [s.est_duration_s for s in out.shots] == [6.0, 4.5]
    assert [s.origin_ids for s in out.shots] == [["sh1"], ["sh2"]]
    assert out.order is not None and out.order.branch == Branch.VIDEO
    assert out.panels == []


def test_migrate_unknown_branch_readonly():
    out = migrate_legacy_shots(_legacy_shots(), None)
    assert out.read_only
    assert out.panels == [] and out.shots == [] and out.order is None
    assert out.reason


def test_migrate_video_zero_duration_readonly():
    out = migrate_legacy_shots(_legacy_shots(), Branch.VIDEO)  # duration=0 仅在漫画语境解释
    assert out.read_only
    assert "sh1" in out.reason


def test_migrate_does_not_mutate_legacy():
    legacy = _legacy_shots()
    before = [dataclasses.asdict(s) for s in legacy]
    migrate_legacy_shots(legacy, Branch.COMIC)
    assert [dataclasses.asdict(s) for s in legacy] == before


def test_audio_duration_from_samples_not_text():
    seg = AudioSegment(
        id=new_id("aud"),
        dialogue_id="d1",
        speaker="阿灯",
        voice_version="v1",
        artifact_id="art-1",
        sample_count=48000,
        sample_rate=48000,
    )
    assert seg.duration_s == Fraction(1)
    assert "text" not in _field_names(AudioSegment)  # 时长真源是正式文件采样数


def test_clip_timing_has_no_absolute_start():
    assert not (_field_names(ClipTimingRevision) & {"start_frame", "absolute_start", "global_start"})
    t = ClipTimingRevision(id=new_id("ct"), shot_id="shot-1", fps=Fraction(25), required_frames=50)
    assert t.required_frames == 50


def _timings() -> tuple[OrderRevision, dict[str, ClipTimingRevision], dict[str, AudioSegment]]:
    order = OrderRevision(id=new_id("ord"), branch=Branch.VIDEO, object_ids=("shot-a", "shot-b"))
    timings = {
        "shot-a": ClipTimingRevision(id="ct-a", shot_id="shot-a", fps=Fraction(25), required_frames=25),
        "shot-b": ClipTimingRevision(id="ct-b", shot_id="shot-b", fps=Fraction(25), required_frames=50),
    }
    audio = {
        "shot-a": AudioSegment(
            id="aud-a", dialogue_id="d1", speaker="阿灯", voice_version="v1",
            artifact_id="art-a", sample_count=24000, sample_rate=48000,
        )
    }
    return order, timings, audio


def test_freeze_timeline_integer_frames():
    order, timings, audio = _timings()
    tl = freeze_timeline(order, timings, audio)
    assert tl.order_revision_id == order.id
    assert [(e.start_frame, e.end_frame) for e in tl.entries] == [(0, 25), (25, 75)]
    assert tl.total_frames == 75
    assert tl.entries[0].audio_segment_id == "aud-a"
    assert (tl.entries[0].sample_start, tl.entries[0].sample_end) == (0, 24000)
    assert tl.entries[1].audio_segment_id is None  # 静默镜头


def test_freeze_timeline_overlap_transition():
    order, timings, audio = _timings()
    tl = freeze_timeline(order, timings, audio, transitions=[{"after": "shot-a", "overlap_frames": 10}])
    assert [(e.start_frame, e.end_frame) for e in tl.entries] == [(0, 25), (15, 65)]
    assert tl.total_frames == 65  # 最大结束帧，不是简单求和


def test_freeze_timeline_rejects_excessive_overlap():
    order, timings, audio = _timings()
    with pytest.raises(ValueError):
        freeze_timeline(order, timings, audio, transitions=[{"after": "shot-a", "overlap_frames": 30}])


def test_freeze_timeline_rejects_mixed_fps():
    order, timings, audio = _timings()
    timings["shot-b"] = ClipTimingRevision(id="ct-b", shot_id="shot-b", fps=Fraction(30), required_frames=50)
    with pytest.raises(ValueError):
        freeze_timeline(order, timings, audio)


def test_timeline_entry_rejects_non_integer_frames():
    with pytest.raises(ValueError):
        TimelineEntry(shot_id="s", clip_timing_id="ct", start_frame=1.5, end_frame=10)
    with pytest.raises(ValueError):
        TimelineEntry(shot_id="s", clip_timing_id="ct", start_frame=10, end_frame=10)


def test_dependency_closure_transitive_and_cycle():
    edges = {"export": {"page"}, "page": {"panel"}, "panel": {"asset"}, "asset": set()}
    assert dependency_closure(edges, ["export"]) == frozenset({"export", "page", "panel", "asset"})
    with pytest.raises(ValueError):
        dependency_closure({"a": {"b"}, "b": {"a"}}, ["a"])


def test_export_snapshot_closed_set():
    snap = ExportSnapshot(
        id=new_id("exp"), branch=Branch.COMIC,
        artifact_ids=frozenset({"page-1", "panel-1"}), layout_id="layout-1",
    )
    assert snap.timeline_id is None
    assert "panel-1" in snap.artifact_ids


def test_asset_revision_immutable_versioned_ref():
    a1 = AssetRevision(asset_id="char-adeng", revision=1, kind="character", name="阿灯")
    a2 = AssetRevision(asset_id="char-adeng", revision=2, kind="character", name="阿灯（少年）")
    assert a1.ref == "char-adeng@1" and a2.ref == "char-adeng@2"
    with pytest.raises(dataclasses.FrozenInstanceError):
        a1.name = "改名"  # 版本不可变；改名走新版本


def test_visual_variant_owner_and_ratio():
    v = VisualVariant(id=new_id("vv"), artifact_id="art-1", owner_id="panel-1", aspect_ratio="16:9")
    assert v.owner_id == "panel-1"