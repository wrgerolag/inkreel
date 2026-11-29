"""mock 端到端：无 GPU/无模型即可跑通流水线骨架。
小说文本 → 剧本 → 分格 → 排版 → 导出，验证稳定内核与插件契约协同。"""
from pathlib import Path

from inkreel.core.models import StepState
from inkreel.core.orchestrator import Orchestrator


def test_mock_pipeline_end_to_end(registry, store):
    orch = Orchestrator(registry, store)
    result = orch.run_pipeline("第一章 雪夜。少年阿灯提灯独行，路灯忽明忽暗。", mode="comic")

    assert result.script
    assert len(result.shots) > 0
    assert len(result.panels) == len(result.shots)
    assert result.export is not None
    assert Path(result.export.path).exists()
    assert result.export.manifest.plugin_id.startswith("mock")
    assert all(state == StepState.LOCKED for state in result.states.values())
    assert {"S1", "S3", "S5", "C1", "C3"} <= set(result.states)


def test_pipeline_panels_are_cacheable(registry, store):
    orch = Orchestrator(registry, store)
    r1 = orch.run_pipeline("同一部小说", mode="comic")
    r2 = orch.run_pipeline("同一部小说", mode="comic")
    assert [p.sha256 for p in r1.panels] == [p.sha256 for p in r2.panels]
