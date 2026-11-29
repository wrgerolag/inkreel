"""内核数据模型。schema_version 用于产物格式演进的迁移路径。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class StepState(str, Enum):
    DRAFT = "draft"
    GENERATING = "generating"
    PREVIEW = "preview"
    REVISING = "revising"
    LOCKED = "locked"


@dataclass
class Chapter:
    """S0 解析产物：一个章节（小说 txt/epub 输入路径）。"""

    id: str
    title: str
    text: str
    index: int


@dataclass
class Character:
    id: str
    name: str
    description: str = ""
    asset_ref: str | None = None


@dataclass
class Event:
    """S1 事件表行：每章一个事件（v2.1 §2.1）。"""

    chapter_id: str
    summary: str
    characters: list[str] = field(default_factory=list)
    thread: str = ""
    emotion: str = ""
    est_duration: float = 0.0


@dataclass
class CharacterProfile:
    """全局角色簿条目：跨卷一致性锚点（姓名/外貌/关系/伏笔）。"""

    name: str
    appearance: str = ""
    relations: str = ""
    notes: str = ""


@dataclass
class StoryAnalysis:
    events: list[Event] = field(default_factory=list)
    character_book: list[CharacterProfile] = field(default_factory=list)


@dataclass
class Shot:
    """旧版统一分镜数据（v2.1 遗留，duration=0 表示分格）。

    仅作旧会话链路与迁移来源保留；新代码使用 domain.PanelSpec/ShotSpec，
    迁移见 domain.migrate_legacy_shots（M2R-2/3 重写会话后移除）。
    """

    id: str
    description: str
    scene_id: str = ""
    dialogue: list[str] = field(default_factory=list)
    emotion: str = ""
    camera: str = ""
    duration: float = 0.0
    characters: list[str] = field(default_factory=list)


@dataclass
class Manifest:
    """产物运行清单：可复现、可追溯（v2.1 §13.4）。"""

    plugin_id: str
    plugin_version: str
    params: dict = field(default_factory=dict)
    seed: int | None = None
    upstream_hashes: list[str] = field(default_factory=list)
    schema_version: int = 1


@dataclass
class Artifact:
    id: str
    kind: str
    path: str
    sha256: str
    manifest: Manifest
