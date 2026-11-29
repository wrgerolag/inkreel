"""审批门会话引擎测试：暂停 → 建议 → 修订计划 → 确认 → 锁定 → 回滚。

M2 共享前段扩为 S0/S1/S2/S3，S5 画面位于前段之后；下游 C1/C3（漫画）或 V1/V3（视频）。
"""
import pytest

from inkreel.core.models import StepState
from inkreel.core.session import ProjectSession


def make_session(registry, store, mode="comic"):
    return ProjectSession("p1", "第一章 雪夜。少年阿灯提灯独行。", mode, registry, store)


def s5_index(session):
    return next(i for i, st in enumerate(session.steps) if st.id == "S5")


def drive_to_panels(session):
    for _ in range(5):             # S0/S1/S2/S3/S4 共享前段
        session.run_current()
        session.lock()
    session.run_current()          # S5 -> preview (panels v1)


def test_run_pauses_at_preview(registry, store):
    s = make_session(registry, store)
    snap = s.run_current()         # S0 导入解析
    assert snap["steps"][0]["state"] == "preview"
    assert snap["steps"][0]["version_count"] == 1
    assert snap["cur"] == 0
    assert len(snap["preview"]["chapters"]) >= 1


def test_feedback_requires_preview(registry, store):
    s = make_session(registry, store)
    with pytest.raises(ValueError):
        s.feedback("改一下")


def test_feedback_then_confirm_creates_new_version(registry, store):
    s = make_session(registry, store)
    drive_to_panels(s)
    idx = s5_index(s)
    v1_hashes = [p["sha256"] for p in s.snapshot()["preview"]["panels"]]

    plan = s.feedback("整体再暗一点，重抽")
    assert plan["regenerate"] is True
    assert s.step_states["S5"] == StepState.REVISING
    assert s.pending_plan is not None

    snap = s.confirm()
    assert snap["steps"][idx]["state"] == "preview"
    assert snap["steps"][idx]["version_count"] == 2
    assert s.pending_plan is None
    v2_hashes = [p["sha256"] for p in snap["preview"]["panels"]]
    assert v1_hashes != v2_hashes


def test_lock_advances_to_next_step(registry, store):
    s = make_session(registry, store)
    s.run_current()
    snap = s.lock()
    assert snap["steps"][0]["state"] == "locked"
    assert snap["cur"] == 1
    assert snap["steps"][1]["state"] == "draft"


def test_rollback_restores_prior_version(registry, store):
    s = make_session(registry, store)
    drive_to_panels(s)
    idx = s5_index(s)
    v1_hashes = [p["sha256"] for p in s.snapshot()["preview"]["panels"]]
    s.feedback("重抽")
    s.confirm()
    assert s.current_version["S5"] == 2

    snap = s.rollback("S5", 1)
    assert snap["steps"][idx]["current_version"] == 1
    assert snap["steps"][idx]["state"] == "preview"
    restored = [p["sha256"] for p in snap["preview"]["panels"]]
    assert restored == v1_hashes


def test_rollback_invalid_version_raises(registry, store):
    s = make_session(registry, store)
    drive_to_panels(s)
    with pytest.raises(ValueError):
        s.rollback("S5", 99)


def test_full_comic_flow_produces_export(registry, store):
    s = make_session(registry, store)
    for _ in s.steps:
        s.run_current()
        s.lock()
    snap = s.snapshot()
    assert all(st["state"] == "locked" for st in snap["steps"])
    assert snap["preview"]["export"] is not None
    assert len(s.trace) > 0


def test_video_mode_steps(registry, store):
    s = make_session(registry, store, mode="video")
    assert [st.id for st in s.steps] == ["S0", "S1", "S2", "S3", "S4", "S5", "V1", "V3"]
    for _ in s.steps:
        s.run_current()
        s.lock()
    assert s.snapshot()["preview"]["final"] is not None