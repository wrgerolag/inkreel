"""pipeline.yml schema v2（总体设计 v2.2 §7.1）：单一配置入口。

默认值 < 项目配置 < 本次运行覆盖；映射递归合并，标量/列表整体替换；
未知字段、非法枚举和矛盾约束在运行前报出字段路径（pydantic extra=forbid）。
相对路径以项目配置所在目录为基准；解析后的生效配置快照带内容摘要进入运行记录。
预设：development（仅模拟引擎）与 local（本地已安装真实插件）；远程不在自动备用列表。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ConfigError(ValueError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ProjectCfg(_Strict):
    name: str
    id: str | None = None


class SourceCfg(_Strict):
    kind: Literal["novel", "comic"]
    path: str


class CapabilityCfg(_Strict):
    need: str
    features: list[str] = []
    max_vram_gb: float | None = None
    exclude_license: list[str] = []


class BudgetsCfg(_Strict):
    time_s: float | None = None
    disk_gb: float | None = None
    remote_cost: float | None = None


class ExecutionCfg(_Strict):
    preset: Literal["development", "local"] = "development"
    max_attempts_per_object: int = Field(default=3, ge=1)
    max_parallel_heavy: int = Field(default=1, ge=1)
    fps: int = Field(default=25, ge=1)
    audio_sample_rate: int = Field(default=48000, ge=1)
    budgets: BudgetsCfg = BudgetsCfg()


class GatesCfg(_Strict):
    auto_mode: bool = False
    always_confirm: list[str] = ["S3", "C3", "V3"]


class ComicCanvasCfg(_Strict):
    page_ratio: str = "3:4"
    panel_ratio: str | None = None


class VideoCanvasCfg(_Strict):
    ratio: str = "16:9"
    resolution: Literal["720p", "1080p"] = "1080p"


class CanvasCfg(_Strict):
    strategy: Literal["reuse_when_fit", "video_primary", "comic_primary", "dual_full"] = "reuse_when_fit"
    comic: ComicCanvasCfg = ComicCanvasCfg()
    video: VideoCanvasCfg = VideoCanvasCfg()


class OutputsCfg(_Strict):
    dir: str = "outputs"


class StorageCfg(_Strict):
    artifacts_dir: str = "artifacts"
    db_path: str = "project.db"
    work_dir: str = "work"


class PipelineConfig(_Strict):
    schema_version: Literal[2] = 2
    project: ProjectCfg
    sources: list[SourceCfg] = []
    mode: Literal["comic", "video", "dual"] = "comic"
    capabilities: dict[str, CapabilityCfg] = {}
    plugins: list[str] = []
    plugin_options: dict[str, dict[str, Any]] = {}
    execution: ExecutionCfg = ExecutionCfg()
    gates: GatesCfg = GatesCfg()
    canvas: CanvasCfg = CanvasCfg()
    outputs: OutputsCfg = OutputsCfg()
    storage: StorageCfg = StorageCfg()


DEVELOPMENT_PLUGINS = ["mock-llm", "mock-image", "mock-tts", "mock-typesetter", "mock-video"]


def preset_defaults(preset: str) -> dict:
    if preset == "development":
        return {"execution": {"preset": "development"}, "plugins": list(DEVELOPMENT_PLUGINS)}
    if preset == "local":
        return {"execution": {"preset": "local"}, "plugins": []}
    raise ConfigError(f"未知预设：{preset}（仅 development / local）")


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _validate(data: dict) -> PipelineConfig:
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as e:
        parts = [".".join(str(p) for p in err["loc"]) + ": " + err["msg"] for err in e.errors()]
        raise ConfigError("配置校验失败：" + "；".join(parts)) from e


@dataclass(frozen=True)
class EffectiveConfig:
    config: PipelineConfig
    base_dir: Path
    snapshot: dict
    digest: str


_PATH_FIELDS = (
    ("outputs", "dir"),
    ("storage", "artifacts_dir"),
    ("storage", "db_path"),
    ("storage", "work_dir"),
)


def _resolve_snapshot(cfg: PipelineConfig, base: Path) -> dict:
    snapshot = cfg.model_dump(mode="json")
    for src in snapshot["sources"]:
        src["path"] = str((base / src["path"]).resolve())
    for section, key in _PATH_FIELDS:
        snapshot[section][key] = str((base / snapshot[section][key]).resolve())
    return snapshot


def _digest(snapshot: dict) -> str:
    canonical = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_config(
    path: str | Path,
    overrides: dict | None = None,
    preset: str | None = None,
) -> EffectiveConfig:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("配置根须为映射（mapping）")
    execution = raw.get("execution")
    file_preset = execution.get("preset") if isinstance(execution, dict) else None
    eff_preset = preset or file_preset or "development"
    merged = deep_merge(preset_defaults(eff_preset), raw)
    if overrides:
        merged = deep_merge(merged, overrides)
    cfg = _validate(merged)
    base = path.resolve().parent
    snapshot = _resolve_snapshot(cfg, base)
    return EffectiveConfig(config=cfg, base_dir=base, snapshot=snapshot, digest=_digest(snapshot))


def default_config(preset: str = "development") -> EffectiveConfig:
    """无配置文件时的内置默认（开发/测试用）；路径保持相对，快照不解析到具体目录。"""
    merged = deep_merge(preset_defaults(preset), {"project": {"name": "未命名项目"}})
    cfg = _validate(merged)
    snapshot = cfg.model_dump(mode="json")
    return EffectiveConfig(config=cfg, base_dir=Path.cwd(), snapshot=snapshot, digest=_digest(snapshot))