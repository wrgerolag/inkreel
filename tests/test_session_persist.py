"""会话层持久化验收（M2R-2 AC-02/05）：会话经 ProjectDB 持久化状态与产物。

AC-02 局部修订：双分支共享前段，漫画回滚画面后视频分支产物恰为失效后代。
AC-05 崩溃恢复：生成中途失败留下 running 作业，reopen 后自动标 interrupted 且可继续。
重复发布返回既有版本，迟到/冲突结果记录但不覆盖。
"""
from __future__ import annotations

import pytest

from inkreel.core.projectdb import ProjectDB
from inkreel.core.registry import Registry
from inkreel.core.session import ProjectSession
from inkreel.core.store import ArtifactStore
from inkreel.plugins.mock import register_all


def _session(tmp_path, pid="p1", mode="comic", db=None):
    reg = Registry()
    register_all(reg)
    store = ArtifactStore(tmp_path / "artifacts")
    return ProjectSession(pid, "第一章 雪夜。少年阿灯提灯独行。", mode, reg, store, db=db), reg, store


def _drive_all(s):
    for _ in s.steps:
        s.run_current()
        s.lock()


def test_session_persists_and_reopens(tmp_path):
    s, reg, store = _session(tmp_path)
    _drive_all(s)
    snap_before = s.snapshot()
    db_path = s.db.path
    s.close()

    db2 = ProjectDB(db_path)
    s2 = ProjectSession("p1", "第一章 雪夜。少年阿灯提灯独行。", "comic", reg, store, db=db2)
    snap_after = s2.snapshot()

    assert [st["state"] for st in snap_after["steps"]] == ["locked"] * len(snap_after["steps"])
    assert snap_after["preview"]["export"] is not None
    assert [p["sha256"] for p in snap_after["preview"]["panels"]] == [p["sha256"] for p in snap_before["preview"]["panels"]]
    assert len(snap_after["trace"]) > 0
    s2.close()


def test_session_rollback_after_reopen(tmp_path):
    s, reg, store = _session(tmp_path)
    for _ in range(5):             # S0/S1/S2/S3/S4 lock
        s.run_current()
        s.lock()
    s.run_current()              # S5 v1（preview，不锁定）
    s.feedback("重抽")
    s.confirm()                  # S5 v2
    v1_hashes = [a.sha256 for a in s.versions["S5"][0].artifacts]
    db_path = s.db.path
    s.close()

    db2 = ProjectDB(db_path)
    s2 = ProjectSession("p1", "", "comic", reg, store, db=db2)
    snap = s2.rollback("S5", 1)
    assert snap["steps"][next(i for i, st in enumerate(snap["steps"]) if st["id"] == "S5")]["current_version"] == 1
    assert [p["sha256"] for p in snap["preview"]["panels"]] == v1_hashes
    s2.close()


def test_session_crash_recovery_resumes(tmp_path):
    s, reg, store = _session(tmp_path)
    s.run_current()
    s.lock()
    s.run_current()
    s.lock()

    # 注入一个 running 作业（模拟崩溃时的在飞作业）
    job_id = s.db.create_job(s.id, "step:S2", [("S2", ["script"], "shared")])
    att_id = s.db.start_attempt(job_id, "mock-llm")
    db_path = s.db.path
    s.close()

    db2 = ProjectDB(db_path)
    job = db2.job(job_id)
    assert job["status"] == "interrupted", "recover() 应将 running 作业标为 interrupted"
    att = db2.attempt(att_id)
    assert att["status"] == "interrupted"

    # 重建会话：meta 仍在 S1 locked 后（cur=2），可继续推进 S2
    s2 = ProjectSession("p1", "第一章 雪夜。少年阿灯提灯独行。", "comic", reg, store, db=db2)
    assert s2.current_step().id == "S2"
    snap = s2.run_current()
    assert snap["steps"][2]["state"] == "preview"
    s2.close()


def test_dual_branch_shared_front_reuse_and_stale(tmp_path):
    db_path = tmp_path / "projects" / "p1" / "project.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = ProjectDB(db_path, blob_root=db_path.parent / "blobs")

    comic, reg, store = _session(tmp_path, pid="p1", mode="comic", db=db)
    for _ in range(5):             # S0/S1/S2/S3/S4 lock
        comic.run_current()
        comic.lock()
    comic.run_current()          # S5 v1（preview，未锁定）
    v1_hashes = [p.sha256 for p in comic.context["panels"]]

    video = ProjectSession("p1", "第一章 雪夜。少年阿灯提灯独行。", "video", reg, store, db=db)
    assert [s.id for s in video.steps] == ["S0", "S1", "S2", "S3", "S4", "S5", "V1", "V3"]
    from inkreel.core.models import StepState
    assert [video.step_states[s.id] for s in video.steps[:5]] == [StepState.LOCKED] * 5
    assert [p.sha256 for p in video.context["panels"]] == v1_hashes

    # 视频分支跑 V1/V3（消费 S5 v1）
    video.run_current()
    video.lock()
    video.run_current()
    video.lock()
    assert video.context["final"] is not None
    v1_clips = [c.id for c in video.versions["V1"][-1].artifacts]

    # 漫画在 S5 preview 状态下确认新版本 → S5 v2
    comic.feedback("重抽")
    comic.confirm()
    comic.lock()                 # S5 v2 锁定
    assert comic.current_version["S5"] == 2
    v2_hashes = [p.sha256 for p in comic.context["panels"]]
    assert v2_hashes != v1_hashes

    # 视频分支 V1 clips 依赖 S5 v1 panels，当前 S5 选择为 v2 → 过期
    stale_video = db.stale_set("p1", "video")
    assert set(v1_clips) <= stale_video, "视频 V1 片段应因上游 S5 选择变化而过期"

    # 漫画回滚到 v1 → 视频 V1 clips 不再过期
    comic.rollback("S5", 1)
    stale_video_after = db.stale_set("p1", "video")
    assert not (set(v1_clips) & stale_video_after), "回滚后视频 V1 片段应不再过期"

    comic.close()
    video.close()
    db.close()
