"""v2.2 领域实体（总体设计 §2.3/§3.3/§4）：稳定 ID、来源引用、独立顺序与资产版本。

统一的是故事语义，不是零时长镜头：PanelSpec 无 duration/顺序字段，
ShotSpec 携带 S3 估算时长（非实测），顺序只存在于 OrderRevision。
拆分/合并产生新 ID 并记录派生来源；已发布 ID 不重用。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Callable, Iterable, Mapping, Sequence

from .models import Shot


class Branch(str, Enum):
    COMIC = "comic"
    VIDEO = "video"


class ReadingDirection(str, Enum):
    LTR = "ltr"
    RTL = "rtl"
    TTB = "ttb"


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


@dataclass(frozen=True)
class SourceRef:
    kind: str
    source_id: str
    locator: str = ""


@dataclass
class StoryUnit:
    id: str
    source: SourceRef | None = None
    scene: str = ""
    characters: list[str] = field(default_factory=list)
    action: str = ""
    dialogue: list[str] = field(default_factory=list)
    description: str = ""


@dataclass
class PanelSpec:
    id: str
    story_unit_ids: list[str] = field(default_factory=list)
    composition: str = ""
    origin_ids: list[str] = field(default_factory=list)


@dataclass
class ShotSpec:
    id: str
    story_unit_ids: list[str] = field(default_factory=list)
    panel_ids: list[str] = field(default_factory=list)
    shot_size: str = ""
    camera: str = ""
    continuity_group: str = ""
    est_duration_s: float = 0.0
    origin_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class OrderRevision:
    id: str
    branch: Branch
    object_ids: tuple[str, ...]
    reading_direction: ReadingDirection = ReadingDirection.LTR


def reorder(order: OrderRevision, new_object_ids: Sequence[str]) -> OrderRevision:
    if sorted(new_object_ids) != sorted(order.object_ids):
        raise ValueError("重排只改排列，不增删对象；拆分/合并须创建新规格并记录派生来源")
    if tuple(new_object_ids) == order.object_ids:
        return order
    return OrderRevision(new_id("ord"), order.branch, tuple(new_object_ids), order.reading_direction)


def split_panel(panel: PanelSpec, parts: int) -> list[PanelSpec]:
    if parts < 2:
        raise ValueError("拆分至少产生 2 个分格")
    return [
        PanelSpec(new_id("panel"), list(panel.story_unit_ids), panel.composition, [panel.id])
        for _ in range(parts)
    ]


def merge_panels(panels: Sequence[PanelSpec]) -> PanelSpec:
    if len(panels) < 2:
        raise ValueError("合并至少需要 2 个分格")
    units: list[str] = []
    for p in panels:
        for u in p.story_unit_ids:
            if u not in units:
                units.append(u)
    return PanelSpec(new_id("panel"), units, "", [p.id for p in panels])


def derive_shots(panel: PanelSpec, count: int) -> list[ShotSpec]:
    if count < 1:
        raise ValueError("镜头数至少为 1")
    return [
        ShotSpec(
            id=new_id("shot"),
            story_unit_ids=list(panel.story_unit_ids),
            panel_ids=[panel.id],
            origin_ids=[panel.id],
        )
        for _ in range(count)
    ]


def montage(panels: Sequence[PanelSpec]) -> ShotSpec:
    if len(panels) < 2:
        raise ValueError("蒙太奇至少组合 2 个分格")
    units: list[str] = []
    for p in panels:
        for u in p.story_unit_ids:
            if u not in units:
                units.append(u)
    return ShotSpec(
        id=new_id("shot"),
        story_unit_ids=units,
        panel_ids=[p.id for p in panels],
        origin_ids=[p.id for p in panels],
    )


@dataclass(frozen=True)
class AssetRevision:
    asset_id: str
    revision: int
    kind: str
    name: str = ""
    reference_images: tuple[str, ...] = ()
    style: str = ""
    outfit_state: str = ""
    origin_asset_id: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.asset_id}@{self.revision}"


@dataclass(frozen=True)
class VisualVariant:
    id: str
    artifact_id: str
    owner_id: str
    aspect_ratio: str
    crop: dict | None = None
    expand: dict | None = None


@dataclass(frozen=True)
class AudioSegment:
    id: str
    dialogue_id: str
    speaker: str
    voice_version: str
    artifact_id: str
    sample_count: int
    sample_rate: int = 48000
    alignment: tuple[tuple[int, int, str], ...] = ()

    @property
    def duration_s(self) -> Fraction:
        return Fraction(self.sample_count, self.sample_rate)


@dataclass(frozen=True)
class ClipTimingRevision:
    id: str
    shot_id: str
    fps: Fraction
    required_frames: int
    segments: tuple[tuple[int, int], ...] = ()
    pad_front_s: Fraction = Fraction(1, 10)
    pad_rear_s: Fraction = Fraction(2, 5)


@dataclass(frozen=True)
class TimelineEntry:
    shot_id: str
    clip_timing_id: str
    start_frame: int
    end_frame: int
    audio_segment_id: str | None = None
    sample_start: int = 0
    sample_end: int = 0

    def __post_init__(self) -> None:
        for name in ("start_frame", "end_frame", "sample_start", "sample_end"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValueError(f"{name} 须为整数帧/采样，收到 {v!r}")
        if self.start_frame < 0 or self.end_frame <= self.start_frame:
            raise ValueError("时间线区间须满足 0 <= start < end")
        if self.sample_end < self.sample_start:
            raise ValueError("音频采样区间倒置")


@dataclass(frozen=True)
class TimelineRevision:
    id: str
    order_revision_id: str
    entries: tuple[TimelineEntry, ...]
    transitions: tuple[dict, ...] = ()
    fps: Fraction = Fraction(25)

    @property
    def total_frames(self) -> int:
        return max((e.end_frame for e in self.entries), default=0)


def freeze_timeline(
    order: OrderRevision,
    timings: Mapping[str, ClipTimingRevision],
    audio: Mapping[str, AudioSegment] | None = None,
    transitions: Sequence[dict] = (),
) -> TimelineRevision:
    """V2a 冻结：按顺序版本与局部定时摆放整数帧区间；不引用 V1/V2b 输出。"""
    audio = audio or {}
    fps_set = {t.fps for t in timings.values()}
    if len(fps_set) > 1:
        raise ValueError("局部定时帧率不一致，须先归一到统一时间线帧率")
    fps = next(iter(fps_set)) if fps_set else Fraction(25)
    overlap_after = {t["after"]: int(t["overlap_frames"]) for t in transitions}
    entries: list[TimelineEntry] = []
    cursor = 0
    prev_shot: str | None = None
    prev_frames = 0
    for shot_id in order.object_ids:
        if shot_id not in timings:
            raise ValueError(f"镜头 {shot_id} 缺少局部定时版本")
        timing = timings[shot_id]
        overlap = overlap_after.get(prev_shot, 0) if prev_shot is not None else 0
        if overlap < 0 or overlap > prev_frames:
            raise ValueError("转场重叠须在前一镜头帧数范围内")
        start = cursor - overlap
        end = start + timing.required_frames
        seg = audio.get(shot_id)
        entries.append(
            TimelineEntry(
                shot_id=shot_id,
                clip_timing_id=timing.id,
                start_frame=start,
                end_frame=end,
                audio_segment_id=seg.id if seg else None,
                sample_start=0,
                sample_end=seg.sample_count if seg else 0,
            )
        )
        cursor = end
        prev_shot = shot_id
        prev_frames = timing.required_frames
    return TimelineRevision(new_id("tl"), order.id, tuple(entries), tuple(transitions), fps)


@dataclass(frozen=True)
class ExportSnapshot:
    id: str
    branch: Branch
    artifact_ids: frozenset[str]
    timeline_id: str | None = None
    layout_id: str | None = None


def evolve_asset(asset: AssetRevision, **updates: str) -> AssetRevision:
    """创建资产新版本（revision+1）；只改单个目标时失效集可确定。

    允许字段：name, style, outfit_state, reference_images。
    不可变：asset_id, kind。origin_asset_id 追溯最初来源。
    """
    allowed = {"name", "style", "outfit_state", "reference_images"}
    for k in updates:
        if k not in allowed:
            raise ValueError(f"资产演化不允许字段 {k}（可变：{sorted(allowed)}）")
    refs = updates.get("reference_images", asset.reference_images)
    if isinstance(refs, list):
        refs = tuple(refs)
    return AssetRevision(
        asset_id=asset.asset_id,
        revision=asset.revision + 1,
        kind=asset.kind,
        name=updates.get("name", asset.name),
        reference_images=refs,
        style=updates.get("style", asset.style),
        outfit_state=updates.get("outfit_state", asset.outfit_state),
        origin_asset_id=asset.origin_asset_id or asset.asset_id,
    )


def affect_set(
    consumers: Iterable[str],
    asset_ref: str,
    current_ref_for: Callable[[str], str],
) -> frozenset[str]:
    """计算资产演化失效集：消费了该资产且当前仍指向旧版本的产物。

    consumers: 消费过该 asset_id 的 artifact_id 集合。
    asset_ref: 被演化的旧版本引用（如 "asset-abc@1"）。
    current_ref_for: 给定 artifact_id，返回其当前使用的同 asset_id 引用。
    只改单个目标（evolve_asset 只 bump 一个 asset_id 的 revision）时，
    失效集 = {消费过该 asset 的产物中，当前引用仍等于旧版本者}。
    """
    stale: set[str] = set()
    for art_id in consumers:
        if current_ref_for(art_id) == asset_ref:
            stale.add(art_id)
    return frozenset(stale)


def dependency_closure(edges: Mapping[str, Iterable[str]], roots: Iterable[str]) -> frozenset[str]:
    seen: set[str] = set()
    visiting: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ValueError(f"依赖图存在循环：{node}")
        if node in seen:
            return
        visiting.add(node)
        for dep in edges.get(node, ()):
            visit(dep)
        visiting.remove(node)
        seen.add(node)

    for r in roots:
        visit(r)
    return frozenset(seen)


@dataclass
class MigrationOutcome:
    read_only: bool
    reason: str = ""
    story_units: list[StoryUnit] = field(default_factory=list)
    panels: list[PanelSpec] = field(default_factory=list)
    shots: list[ShotSpec] = field(default_factory=list)
    order: OrderRevision | None = None


def migrate_legacy_shots(shots: Sequence[Shot], branch: Branch | None) -> MigrationOutcome:
    """旧 Shot（v2.1 duration=0 抽象）迁移：旧 ID 保留为派生来源，不改写输入与旧导出。

    duration=0 仅在显式漫画分支语境下解释；分支不明或视频分支出现零时长记录时
    不猜测来源，整体保持只读。
    """
    if branch is None:
        return MigrationOutcome(read_only=True, reason="分支未知，不猜测来源；旧数据保持只读")
    if branch is Branch.VIDEO:
        zero = [s.id for s in shots if s.duration <= 0]
        if zero:
            return MigrationOutcome(
                read_only=True,
                reason=f"duration=0 仅在漫画分支语境解释；视频分支来源不明：{', '.join(zero)}",
            )
    units: list[StoryUnit] = []
    panels: list[PanelSpec] = []
    new_shots: list[ShotSpec] = []
    for s in shots:
        unit = StoryUnit(
            id=new_id("su"),
            source=SourceRef(kind="legacy_shot", source_id=s.id),
            scene=s.scene_id,
            characters=list(s.characters),
            action=s.description,
            dialogue=list(s.dialogue),
            description=s.description,
        )
        units.append(unit)
        if branch is Branch.COMIC:
            panels.append(
                PanelSpec(
                    id=new_id("panel"),
                    story_unit_ids=[unit.id],
                    composition=s.description,
                    origin_ids=[s.id],
                )
            )
        else:
            new_shots.append(
                ShotSpec(
                    id=new_id("shot"),
                    story_unit_ids=[unit.id],
                    camera=s.camera,
                    est_duration_s=s.duration,
                    origin_ids=[s.id],
                )
            )
    object_ids = tuple(p.id for p in panels) if branch is Branch.COMIC else tuple(s.id for s in new_shots)
    order = OrderRevision(new_id("ord"), branch, object_ids)
    return MigrationOutcome(read_only=False, story_units=units, panels=panels, shots=new_shots, order=order)