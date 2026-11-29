"""编排器：经注册表解析适配器跑步骤，记录检查点状态。

M0 用 mock 自动锁定证明流水线骨架；审批门暂停/修订/回滚的状态转移由 state.py
纯函数保证，M1 接入 UI 时按 gates.auto_mode 决定是否停在 PREVIEW。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .models import Artifact, Manifest, Shot, StepState
from .registry import Registry
from .store import ArtifactStore


@dataclass
class PipelineResult:
    script: str
    shots: list[Shot]
    panels: list[Artifact]
    export: Artifact | None
    states: dict[str, StepState] = field(default_factory=dict)


class Orchestrator:
    def __init__(self, registry: Registry, store: ArtifactStore) -> None:
        self.registry = registry
        self.store = store

    def run_pipeline(self, novel_text: str, mode: str = "comic") -> PipelineResult:
        states: dict[str, StepState] = {}

        llm = self.registry.resolve("llm")
        script = llm.complete(f"故事分析：{novel_text}")
        states["S1"] = StepState.LOCKED

        raw = llm.complete("分镜", schema={"kind": "shots"})
        shots = [Shot(**d) for d in json.loads(raw)]
        states["S3"] = StepState.LOCKED

        image = self.registry.resolve("image.anime")
        panels: list[Artifact] = []
        for i, shot in enumerate(shots):
            data = image.generate(shot.description, (768, 1024), seed=i)
            manifest = Manifest(
                plugin_id=image.plugin_id,
                plugin_version=image.plugin_version,
                params={"size": [768, 1024]},
                seed=i,
            )
            panels.append(self.store.save("panel", data, manifest))
        states["S5"] = StepState.LOCKED

        typeset = self.registry.resolve("typeset")
        pages: list[Artifact] = []
        for shot, panel in zip(shots, panels):
            laid = typeset.layout(Path(panel.path).read_bytes(), shot.dialogue)
            manifest = Manifest(
                plugin_id=typeset.plugin_id,
                plugin_version=typeset.plugin_version,
                upstream_hashes=[panel.sha256],
            )
            pages.append(self.store.save("page", laid, manifest))
        states["C1"] = StepState.LOCKED

        export_bytes = b"".join(Path(p.path).read_bytes() for p in pages)
        export_manifest = Manifest(
            plugin_id=typeset.plugin_id,
            plugin_version=typeset.plugin_version,
            params={"mode": mode},
            upstream_hashes=[p.sha256 for p in pages],
        )
        export = self.store.save("export", export_bytes, export_manifest)
        states["C3"] = StepState.LOCKED

        return PipelineResult(
            script=script, shots=shots, panels=panels, export=export, states=states
        )
