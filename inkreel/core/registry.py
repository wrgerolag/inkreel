"""能力注册表与路由（纯函数）。模型名只存在于 PluginSpec/配置，内核零模型名。

选路次序（v2.2 §5.2）：满足全部必需能力与特性 → 设备/显存/许可证约束 →
用户配置优先级 → 同环境实测成本。mock（dev_only）只参与开发预设，
不因显存为零抢占真实生产任务。换模型 = 注册新 PluginSpec，内核代码不动。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence


class NoPluginError(LookupError):
    pass


@dataclass
class PluginSpec:
    id: str
    capability: str
    version: str
    vram_gb: float
    license: str
    factory: Callable
    features: tuple[str, ...] = ()
    dev_only: bool = False


def route(
    specs: Sequence[PluginSpec],
    capability: str,
    *,
    required_features: Iterable[str] = (),
    max_vram: float | None = None,
    exclude_license: Iterable[str] = (),
    allow_dev: bool = False,
    priorities: Mapping[str, int] | None = None,
    costs: Mapping[str, float] | None = None,
) -> PluginSpec:
    required = set(required_features)
    excluded = set(exclude_license)
    priorities = priorities or {}
    costs = costs or {}
    reasons: list[str] = []
    candidates: list[PluginSpec] = []
    for s in specs:
        if s.capability != capability:
            continue
        if s.dev_only and not allow_dev:
            reasons.append(f"{s.id}: mock 插件只参与开发预设")
            continue
        missing = required - set(s.features)
        if missing:
            reasons.append(f"{s.id}: 缺少特性 {sorted(missing)}")
            continue
        if max_vram is not None and s.vram_gb > max_vram:
            reasons.append(f"{s.id}: 显存 {s.vram_gb}GB 超过上限 {max_vram}GB")
            continue
        if s.license in excluded:
            reasons.append(f"{s.id}: 许可证 {s.license} 被配置排除")
            continue
        candidates.append(s)
    if not candidates:
        detail = "；".join(reasons) if reasons else "该能力无注册插件"
        raise NoPluginError(f"无满足能力 '{capability}' 的插件：{detail}")
    return min(
        candidates,
        key=lambda s: (priorities.get(s.id, 0), costs.get(s.id, float("inf")), s.vram_gb, s.id),
    )


def select(
    specs: list[PluginSpec],
    capability: str,
    max_vram: float | None = None,
    exclude_license: list[str] | None = None,
) -> PluginSpec:
    """旧入口：无特性要求的开发预设路由，保持既有调用方行为。"""
    return route(
        specs, capability,
        max_vram=max_vram, exclude_license=exclude_license or (), allow_dev=True,
    )


class Registry:
    def __init__(self, allow_dev: bool = True) -> None:
        self._specs: list[PluginSpec] = []
        self.allow_dev = allow_dev

    def register(self, spec: PluginSpec) -> None:
        self._specs.append(spec)

    def resolve(
        self,
        capability: str,
        max_vram: float | None = None,
        exclude_license: list[str] | None = None,
        *,
        required_features: Iterable[str] = (),
        priorities: Mapping[str, int] | None = None,
        costs: Mapping[str, float] | None = None,
    ):
        spec = route(
            self._specs,
            capability,
            required_features=required_features,
            max_vram=max_vram,
            exclude_license=exclude_license or (),
            allow_dev=self.allow_dev,
            priorities=priorities,
            costs=costs,
        )
        return spec.factory()

    def specs(self) -> list[PluginSpec]:
        return list(self._specs)