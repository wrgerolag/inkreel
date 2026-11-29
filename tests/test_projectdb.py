"""M2R-2 持久化协议测试（总体设计 v2.2 §3/§9，AC-02/05）。

幂等命令、子项输出槽位唯一发布、重复/冲突/迟到结果、失效传播、
回滚快照、导出依赖闭包、事件游标、崩溃恢复、blob 完整性与孤儿文件。
全部用模拟数据验证协议，不依赖真实模型。
"""
from __future__ import annotations

import hashlib
import json
import time

import pytest

from inkreel.core.projectdb import (
    ConflictError,
    CorruptArtifactError,
    ProjectDB,
    PublishRejected,
)


@pytest.fixture
def db(tmp_path):
    d = ProjectDB(tmp_path / "project.db")
    d.create_project("p1", "测试项目", "comic")
    return d


def _job_with_item(db, slots=("image",), branch="comic", object_id="panel-1"):
    job = db.create_job("p1", "generate", [(object_id, list(slots), branch)])
    attempt = db.start_attempt(job, "mock-image")
    item = db.items_of_job(job)[0]["id"]
    return job, attempt, item


def _publish(db, attempt, item, slot="image", data=b"v1", manifest=None, upstreams=()):
    return db.publish(
        "p1", attempt, item, slot, data,
        manifest if manifest is not None else {"plugin_id": "mock-image", "params": {}},
        upstreams=list(upstreams),
    )


# --- 幂等命令 ---

def test_command_idempotent_same_operation_id(db):
    calls = []

    def fn(c):
        calls.append(1)
        return {"answer": 42}

    r1 = db.command("p1", "op-1", 0, fn)
    r2 = db.command("p1", "op-1", 0, fn)  # 重复点击/网络重发
    assert r1 == r2 == {"answer": 42}
    assert len(calls) == 1
    assert db.revision("p1") == 1  # 版本只推进一次


def test_command_conflict_on_stale_revision(db):
    db.command("p1", "op-1", 0, lambda c: {"ok": True})
    with pytest.raises(ConflictError):
        db.command("p1", "op-2", 0, lambda c: {"ok": True})  # 基准版本已变化


def test_command_records_event(db):
    db.command("p1", "op-1", 0, lambda c: {"ok": True})
    events, cursor = db.events_since("p1", 0)
    assert cursor >= 1
    assert any(e["kind"] == "command_committed" for e in events)


# --- 唯一发布 ---

def test_publish_item_succeeds_only_after_all_slots(db):
    job, attempt, item = _job_with_item(db, slots=("image", "thumb"))
    out = _publish(db, attempt, item, "image")
    assert out.status == "published"
    assert db.items_of_job(job)[0]["status"] == "running"
    assert db.job(job)["status"] == "running"
    _publish(db, attempt, item, "thumb", data=b"thumb")
    assert db.items_of_job(job)[0]["status"] == "succeeded"
    assert db.job(job)["status"] == "succeeded"


def test_publish_duplicate_returns_existing_no_new_event(db):
    job, attempt, item = _job_with_item(db)
    out1 = _publish(db, attempt, item, data=b"same")
    _, c1 = db.events_since("p1", 0)
    out2 = _publish(db, attempt, item, data=b"same")
    _, c2 = db.events_since("p1", 0)
    assert out2.status == "duplicate"
    assert out2.artifact_id == out1.artifact_id
    assert c2 == c1  # 无新成功事件


def test_publish_conflict_never_overwrites(db):
    job, attempt, item = _job_with_item(db)
    out1 = _publish(db, attempt, item, data=b"first")
    out2 = _publish(db, attempt, item, data=b"different")
    assert out2.status == "conflict"
    assert out2.artifact_id == out1.artifact_id
    assert db.read_artifact(out1.artifact_id) == b"first"
    events, _ = db.events_since("p1", 0)
    assert any(e["kind"] == "publish_conflict" for e in events)


def test_publish_different_manifest_same_bytes_is_conflict(db):
    job, attempt, item = _job_with_item(db)
    _publish(db, attempt, item, data=b"x", manifest={"params": {"seed": 1}})
    out = _publish(db, attempt, item, data=b"x", manifest={"params": {"seed": 2}})
    assert out.status == "conflict"  # 相同字节不同参数仍是不同产物版本，槽位冲突记录


def test_manual_redraw_new_item_keeps_both_versions(db):
    job1, att1, item1 = _job_with_item(db)
    out1 = _publish(db, att1, item1, data=b"v1")
    job2 = db.create_job("p1", "redraw", [("panel-1", ["image"], "comic")])
    att2 = db.start_attempt(job2, "mock-image")
    item2 = db.items_of_job(job2)[0]["id"]
    out2 = _publish(db, att2, item2, data=b"v2")
    assert out2.status == "published"
    assert out2.artifact_id != out1.artifact_id
    assert db.read_artifact(out1.artifact_id) == b"v1"
    assert db.read_artifact(out2.artifact_id) == b"v2"


def test_retry_reuses_item_and_slot(db):
    job, attempt, item = _job_with_item(db)
    db.finish_attempt(attempt, "failed")
    attempt2 = db.start_attempt(job, "mock-image")  # 新尝试，同一子项同一槽位
    out = _publish(db, attempt2, item, data=b"retry-ok")
    assert out.status == "published"
    assert db.items_of_job(job)[0]["status"] == "succeeded"


def test_publish_rejected_after_cancel(db):
    job, attempt, item = _job_with_item(db)
    db.cancel_attempt(attempt)
    out = _publish(db, attempt, item)
    assert out.status == "rejected_cancelled"
    assert out.artifact_id is None
    assert db.job(job)["status"] == "cancelled"


def test_publish_rejected_on_expired_lease(db):
    job = db.create_job("p1", "generate", [("panel-1", ["image"], "comic")])
    attempt = db.start_attempt(job, "mock-image", lease_s=-1)  # 租约已过期
    item = db.items_of_job(job)[0]["id"]
    out = _publish(db, attempt, item)
    assert out.status == "rejected_late"


def test_publish_rejects_foreign_item(db):
    job, attempt, item = _job_with_item(db)
    job2 = db.create_job("p1", "generate", [("panel-2", ["image"], "comic")])
    item2 = db.items_of_job(job2)[0]["id"]
    with pytest.raises(PublishRejected):
        _publish(db, attempt, item2)


def test_pause_flag_and_checkpoint(db):
    job, attempt, item = _job_with_item(db)
    db.request_pause(job)
    assert db.job(job)["pause_requested"] == 1
    assert db.job(job)["status"] == "running"  # 未到检查点不立即暂停
    db.pause_at_checkpoint(job)
    assert db.job(job)["status"] == "paused"


# --- 依赖与失效传播（AC-02） ---

def _chain(db):
    """asset → image → page；另有无依赖的 independent。"""
    job, att, item = _job_with_item(db, object_id="char-a")
    asset = _publish(db, att, item, data=b"asset-v1").artifact_id
    db.select("p1", "comic", "char-a", asset, operation_id="sel-asset", expected_revision=db.revision("p1"))

    job2, att2, item2 = _job_with_item(db, object_id="panel-1")
    image = _publish(db, att2, item2, data=b"image-v1", upstreams=[asset]).artifact_id
    db.select("p1", "comic", "panel-1", image, operation_id="sel-image", expected_revision=db.revision("p1"))

    job3, att3, item3 = _job_with_item(db, object_id="page-1")
    page = _publish(db, att3, item3, data=b"page-v1", upstreams=[image]).artifact_id
    db.select("p1", "comic", "page-1", page, operation_id="sel-page", expected_revision=db.revision("p1"))

    job4, att4, item4 = _job_with_item(db, object_id="panel-9")
    indep = _publish(db, att4, item4, data=b"indep").artifact_id
    db.select("p1", "comic", "panel-9", indep, operation_id="sel-indep", expected_revision=db.revision("p1"))
    return asset, image, page, indep


def test_invalidation_exact_descendants(db):
    asset, image, page, indep = _chain(db)
    job, att, item = _job_with_item(db, object_id="char-a")
    asset2 = _publish(db, att, item, data=b"asset-v2").artifact_id
    db.select("p1", "comic", "char-a", asset2, operation_id="sel-asset2", expected_revision=db.revision("p1"))
    stale = db.stale_set("p1", "comic")
    assert stale == {image, page}  # 恰为依赖后代
    assert asset not in stale and indep not in stale
    assert db.read_artifact(image) == b"image-v1"  # 过期不删除


def test_reorder_stales_layout_not_images(db):
    asset, image, page, indep = _chain(db)
    # 顺序对象：页布局依赖它，画面不依赖
    job_o, att_o, item_o = _job_with_item(db, object_id="order-1")
    order_v1 = _publish(db, att_o, item_o, data=b"order-v1").artifact_id
    db.select("p1", "comic", "order-1", order_v1, operation_id="sel-order", expected_revision=db.revision("p1"))
    job_l, att_l, item_l = _job_with_item(db, object_id="layout-1")
    layout = _publish(db, att_l, item_l, data=b"layout-v1", upstreams=[order_v1, image]).artifact_id
    db.select("p1", "comic", "layout-1", layout, operation_id="sel-layout", expected_revision=db.revision("p1"))

    job_o2, att_o2, item_o2 = _job_with_item(db, object_id="order-1")
    order_v2 = _publish(db, att_o2, item_o2, data=b"order-v2").artifact_id
    db.select("p1", "comic", "order-1", order_v2, operation_id="sel-order2", expected_revision=db.revision("p1"))
    stale = db.stale_set("p1", "comic")
    assert layout in stale
    assert image not in stale and page not in stale and indep not in stale  # 纯重排不重绘


def test_rollback_new_snapshot_keeps_old_versions(db):
    asset, image, page, indep = _chain(db)
    job, att, item = _job_with_item(db, object_id="panel-1")
    image2 = _publish(db, att, item, data=b"image-v2", upstreams=[asset]).artifact_id
    db.select("p1", "comic", "panel-1", image2, operation_id="sel-image2", expected_revision=db.revision("p1"))
    assert page in db.stale_set("p1", "comic")
    # 回滚 = 选择旧版本形成新快照
    db.rollback("p1", "comic", "panel-1", image, operation_id="rb-1", expected_revision=db.revision("p1"))
    assert db.snapshot("p1")["selections"]["panel-1"] == image
    assert db.read_artifact(image2) == b"image-v2"  # 旧候选保留
    assert page not in db.stale_set("p1", "comic")  # 依赖重新匹配


def test_other_branch_pinned_old_asset_not_stale(db):
    asset, image, page, indep = _chain(db)
    # video 分支桥接复用同一资产版本与画面
    db.select("p1", "video", "char-a", asset, operation_id="v-sel-asset", expected_revision=db.revision("p1"))
    db.select("p1", "video", "panel-1", image, operation_id="v-sel-image", expected_revision=db.revision("p1"))
    job, att, item = _job_with_item(db, object_id="char-a")
    asset2 = _publish(db, att, item, data=b"asset-v2").artifact_id
    db.select("p1", "comic", "char-a", asset2, operation_id="sel-asset2", expected_revision=db.revision("p1"))
    assert image in db.stale_set("p1", "comic")
    assert db.stale_set("p1", "video") == set()  # 另一分支固定旧版本，不自动重链接


def test_export_snapshot_closed_set_and_stale_rejected(db):
    asset, image, page, indep = _chain(db)
    snap = db.export_snapshot("p1", "comic", [page])
    assert snap.artifact_ids == frozenset({page, image, asset})
    assert indep not in snap.artifact_ids
    # 资产更新后，含过期后代的“当前”导出被拒绝
    job, att, item = _job_with_item(db, object_id="char-a")
    asset2 = _publish(db, att, item, data=b"asset-v2").artifact_id
    db.select("p1", "comic", "char-a", asset2, operation_id="sel-asset2", expected_revision=db.revision("p1"))
    with pytest.raises(ConflictError):
        db.export_snapshot("p1", "comic", [page])
    hist = db.export_snapshot("p1", "comic", [page], allow_stale=True)  # 历史快照显式导出
    assert hist.artifact_ids == frozenset({page, image, asset})


# --- 事件游标 ---

def test_events_cursor_monotonic_and_incremental(db):
    s1 = db.append_event("p1", "a", {"n": 1})
    s2 = db.append_event("p1", "b", {"n": 2})
    assert s2 == s1 + 1
    events, cursor = db.events_since("p1", s1)
    assert [e["kind"] for e in events] == ["b"]
    assert cursor == s2
    events2, cursor2 = db.events_since("p1", cursor)
    assert events2 == [] and cursor2 == cursor


# --- 崩溃恢复（AC-05） ---

def test_recovery_interrupts_running_never_succeeds(tmp_path):
    path = tmp_path / "project.db"
    db1 = ProjectDB(path)
    db1.create_project("p1", "崩溃项目", "comic")
    job, attempt, item = _job_with_item(db1, slots=("image", "thumb"))
    _publish(db1, attempt, item, "image", data=b"partial")
    db1.close()  # 模拟进程崩溃：第二槽位未发布

    db2 = ProjectDB(path)
    assert db2.job(job)["status"] == "interrupted"
    assert db2.items_of_job(job)[0]["status"] == "running"  # 不假报成功
    arts = db2.artifacts_of_object("p1", "panel-1")
    assert len(arts) == 1  # 已发布版本仅一份
    assert db2.read_artifact(arts[0]["id"]) == b"partial"


def test_recovery_queries_backend_id(tmp_path):
    path = tmp_path / "project.db"
    db1 = ProjectDB(path, recover_on_open=False)
    db1.create_project("p1", "x", "comic")
    job = db1.create_job("p1", "generate", [("o", ["image"], "comic")])
    attempt = db1.start_attempt(job, "comfyui-image")
    db1.set_backend_id(attempt, "backend-task-77")
    db1.close()

    queried = []

    def hook(backend_id):
        queried.append(backend_id)
        return "succeeded"

    db2 = ProjectDB(path, recover_on_open=False)
    affected = db2.recover(backend_query=hook)
    assert affected == [job]
    assert queried == ["backend-task-77"]
    assert db2.job(job)["status"] == "interrupted"  # 后端状态仅记录，不自动发布
    assert db2.attempt(attempt)["backend_status"] == "succeeded"


def test_orphan_blob_listed_not_deleted(tmp_path):
    db = ProjectDB(tmp_path / "project.db")
    db.create_project("p1", "x", "comic")
    orphan = db.blob_root / "ab" / ("ab" + "0" * 62 + ".bin")
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"orphan")
    found = db.orphan_blobs()
    assert str(orphan) in found
    assert orphan.exists()  # 默认不清理


def test_corrupt_blob_rejected(tmp_path):
    db = ProjectDB(tmp_path / "project.db")
    db.create_project("p1", "x", "comic")
    job, attempt, item = _job_with_item(db)
    out = _publish(db, attempt, item, data=b"good")
    path = db.blob_path(out.artifact_id)
    path.write_bytes(b"tampered")
    with pytest.raises(CorruptArtifactError):
        db.read_artifact(out.artifact_id)
    key = db.make_request_key(upstreams=[], plugin_id="mock-image", plugin_version="0.1", params={})
    db.register_cache_key("p1", key, out.artifact_id)
    assert db.cache_lookup("p1", key) is None  # 损坏不命中缓存


# --- 缓存键与清单边界 ---

def test_request_key_upstream_sensitive_not_output_hash(db):
    k1 = db.make_request_key(upstreams=["a@1"], plugin_id="p", plugin_version="1", params={"x": 1}, seed=7)
    k2 = db.make_request_key(upstreams=["a@2"], plugin_id="p", plugin_version="1", params={"x": 1}, seed=7)
    k3 = db.make_request_key(upstreams=["a@1"], plugin_id="p", plugin_version="1", params={"x": 1}, seed=7)
    assert k1 != k2 and k1 == k3
    assert len(k1) == 64


def test_manifest_secret_rejected(db):
    job, attempt, item = _job_with_item(db)
    with pytest.raises(ValueError):
        _publish(db, attempt, item, manifest={"api_key": "sk-xxx"})
    with pytest.raises(ValueError):
        _publish(db, attempt, item, manifest={"params": {"auth_token": "t"}})


def test_chinese_space_path(tmp_path):
    base = tmp_path / "项目 甲"
    base.mkdir()
    db = ProjectDB(base / "project.db")
    db.create_project("p1", "中文项目", "comic")
    job, attempt, item = _job_with_item(db)
    out = _publish(db, attempt, item, data="中文内容".encode("utf-8"))
    assert db.read_artifact(out.artifact_id) == "中文内容".encode("utf-8")
    assert "项目 甲" in str(db.blob_path(out.artifact_id))