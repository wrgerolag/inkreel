"""SQLite 项目持久化（总体设计 v2.2 §3/§9）：作业/尝试/幂等命令/唯一发布/失效/事件/恢复。

SQLite 是项目与作业状态的真源；单写入者经 BEGIN IMMEDIATE 事务协调。
产物版本（artifact_revisions）与内容文件（blobs）分离：相同字节可共用文件，
不同生成参数仍是不同产物版本。发布唯一约束：project_id + task_item_id + output_slot；
重复相同结果返回既有版本，冲突记录不覆盖，迟到/取消结果拒绝发布。
文件系统与数据库不是跨介质事务：改名后提交前崩溃留下孤儿文件，由对账列出，不自动删除。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .domain import Branch, ExportSnapshot, new_id
from .store import atomic_write, sha256_file

SCHEMA_VERSION = 1

_SECRET_MARKERS = ("api_key", "apikey", "token", "secret", "password", "authorization", "cookie")


class ConflictError(ValueError):
    """基准版本冲突或导出闭包含过期内容。"""


class PublishRejected(ValueError):
    """发布请求不属于有效尝试/子项。"""


class CorruptArtifactError(ValueError):
    """内容文件缺失或哈希不符。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canonical(manifest: dict) -> str:
    return json.dumps(manifest, sort_keys=True, ensure_ascii=False)


def _check_manifest_secrets(manifest: dict) -> None:
    def walk(obj, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                lk = str(k).lower()
                if any(m in lk for m in _SECRET_MARKERS):
                    raise ValueError(f"运行清单不得含凭据字段：{path}{k}")
                walk(v, f"{path}{k}.")
        elif isinstance(obj, (list, tuple)):
            for i, v in enumerate(obj):
                walk(v, f"{path}{i}.")

    walk(manifest, "")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projects(
    id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT 'comic',
    revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS operations(
    operation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, expected_revision INTEGER NOT NULL,
    result_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
    pause_requested INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, n INTEGER NOT NULL, plugin_id TEXT NOT NULL,
    status TEXT NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0, lease_expires_at REAL,
    backend_id TEXT, backend_status TEXT, started_at TEXT NOT NULL, finished_at TEXT);
CREATE TABLE IF NOT EXISTS task_items(
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, object_id TEXT NOT NULL, branch TEXT NOT NULL DEFAULT 'shared',
    required_slots TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS blobs(sha256 TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS artifact_revisions(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, branch TEXT NOT NULL, object_id TEXT NOT NULL,
    task_item_id TEXT, output_slot TEXT, blob_sha256 TEXT NOT NULL, manifest_json TEXT NOT NULL,
    corrupt INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
    UNIQUE(project_id, task_item_id, output_slot));
CREATE TABLE IF NOT EXISTS dependencies(
    artifact_id TEXT NOT NULL, upstream_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'consumes',
    PRIMARY KEY(artifact_id, upstream_id));
CREATE TABLE IF NOT EXISTS selections(
    project_id TEXT NOT NULL, branch TEXT NOT NULL, object_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
    PRIMARY KEY(project_id, branch, object_id));
CREATE TABLE IF NOT EXISTS cache_keys(
    project_id TEXT NOT NULL, request_key TEXT NOT NULL, artifact_id TEXT NOT NULL,
    PRIMARY KEY(project_id, request_key));
CREATE TABLE IF NOT EXISTS events(
    project_id TEXT NOT NULL, seq INTEGER NOT NULL, run_id TEXT, task_id TEXT, attempt_id TEXT,
    kind TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, seq));
CREATE TABLE IF NOT EXISTS exports(
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, branch TEXT NOT NULL,
    artifact_ids_json TEXT NOT NULL, created_at TEXT NOT NULL);
"""


class ProjectDB:
    def __init__(self, path: str | Path, blob_root: str | Path | None = None, recover_on_open: bool = True) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.blob_root = Path(blob_root) if blob_root else self.path.parent / "blobs"
        self.blob_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(_SCHEMA)
        row = self._conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if row is None:
            self._conn.execute("INSERT INTO meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif int(row["value"]) > SCHEMA_VERSION:
            raise ValueError(f"项目数据库版本 {row['value']} 较新，本程序只支持到 {SCHEMA_VERSION}；不降版改写")
        if recover_on_open:
            self.recover()

    def close(self) -> None:
        self._conn.close()

    # --- 元数据（会话/分支状态）---

    def set_meta(self, key: str, value) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, _canonical(value)))

    def get_meta(self, key: str, default=None):
        row = self._conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def jobs_of_project(self, project_id: str, kind: str | None = None) -> list[dict]:
        if kind is None:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE project_id=? ORDER BY rowid", (project_id,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE project_id=? AND kind=? ORDER BY rowid", (project_id, kind)
            ).fetchall()
        return [dict(r) for r in rows]

    def artifacts_of_job(self, job_id: str) -> list[dict]:
        rows = self._conn.execute(
            "SELECT ar.* FROM artifact_revisions ar "
            "JOIN task_items ti ON ar.task_item_id=ti.id "
            "WHERE ti.job_id=? ORDER BY ar.rowid",
            (job_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def artifact_info(self, artifact_id: str) -> dict:
        return dict(self._artifact_row(artifact_id))

    @contextmanager
    def _tx(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise

    # --- 项目与快照 ---

    def create_project(self, project_id: str, name: str, mode: str) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT OR IGNORE INTO projects(id,name,mode) VALUES(?,?,?)",
                (project_id, name, mode),
            )

    def revision(self, project_id: str) -> int:
        row = self._conn.execute("SELECT revision FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise ValueError(f"项目 {project_id} 不存在")
        return row["revision"]

    def snapshot(self, project_id: str, branch: str | None = None) -> dict:
        rows = self._conn.execute(
            "SELECT branch, object_id, artifact_id FROM selections WHERE project_id=?", (project_id,)
        ).fetchall()
        selections: dict[str, str] = {}
        for r in rows:
            if branch is None or r["branch"] in (branch, "shared"):
                selections[r["object_id"]] = r["artifact_id"]
        return {"revision": self.revision(project_id), "selections": selections}

    # --- 幂等命令 ---

    def command(self, project_id: str, operation_id: str, expected_revision: int, fn: Callable) -> dict:
        with self._tx() as c:
            row = c.execute("SELECT result_json FROM operations WHERE operation_id=?", (operation_id,)).fetchone()
            if row is not None:
                return json.loads(row["result_json"])
            cur = c.execute("SELECT revision FROM projects WHERE id=?", (project_id,)).fetchone()
            if cur is None:
                raise ValueError(f"项目 {project_id} 不存在")
            if cur["revision"] != expected_revision:
                raise ConflictError(f"基准版本冲突：期望 {expected_revision}，当前 {cur['revision']}；请重算计划")
            result = fn(c)
            c.execute("UPDATE projects SET revision=revision+1 WHERE id=?", (project_id,))
            c.execute(
                "INSERT INTO operations VALUES(?,?,?,?,?)",
                (operation_id, project_id, expected_revision, _canonical(result), _now()),
            )
            self._event(c, project_id, "command_committed", {"operation_id": operation_id, "revision": cur["revision"] + 1})
            return result

    # --- 作业 / 尝试 / 子项 ---

    def create_job(self, project_id: str, kind: str, items: Sequence[tuple[str, list[str], str]]) -> str:
        job_id = new_id("job")
        with self._tx() as c:
            c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?)", (job_id, project_id, kind, "queued", 0, _now(), _now()))
            for object_id, slots, branch in items:
                c.execute(
                    "INSERT INTO task_items VALUES(?,?,?,?,?,?)",
                    (new_id("item"), job_id, object_id, branch, _canonical(slots), "pending"),
                )
            self._event(c, project_id, "job_created", {"job_id": job_id, "kind": kind, "items": len(items)})
        return job_id

    def start_attempt(self, job_id: str, plugin_id: str, lease_s: float = 3600.0) -> str:
        attempt_id = new_id("att")
        with self._tx() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM attempts WHERE job_id=?", (job_id,)).fetchone()["n"] + 1
            c.execute(
                "INSERT INTO attempts(id,job_id,n,plugin_id,status,cancelled,lease_expires_at,started_at) VALUES(?,?,?,?,?,?,?,?)",
                (attempt_id, job_id, n, plugin_id, "running", 0, time.time() + lease_s, _now()),
            )
            c.execute("UPDATE jobs SET status='running', updated_at=? WHERE id=?", (_now(), job_id))
            c.execute("UPDATE task_items SET status='running' WHERE job_id=? AND status='pending'", (job_id,))
        return attempt_id

    def finish_attempt(self, attempt_id: str, status: str) -> None:
        if status not in ("succeeded", "failed"):
            raise ValueError("尝试结束状态须为 succeeded/failed")
        with self._tx() as c:
            c.execute("UPDATE attempts SET status=?, finished_at=? WHERE id=?", (status, _now(), attempt_id))
            job_id = c.execute("SELECT job_id FROM attempts WHERE id=?", (attempt_id,)).fetchone()["job_id"]
            running = c.execute("SELECT COUNT(*) AS n FROM attempts WHERE job_id=? AND status='running'", (job_id,)).fetchone()["n"]
            if status == "failed" and running == 0:
                c.execute("UPDATE jobs SET status='failed', updated_at=? WHERE id=?", (_now(), job_id))

    def cancel_attempt(self, attempt_id: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE attempts SET cancelled=1, status='cancelled', finished_at=? WHERE id=?", (_now(), attempt_id))
            job_id = c.execute("SELECT job_id FROM attempts WHERE id=?", (attempt_id,)).fetchone()["job_id"]
            running = c.execute("SELECT COUNT(*) AS n FROM attempts WHERE job_id=? AND status='running'", (job_id,)).fetchone()["n"]
            if running == 0:
                c.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE id=?", (_now(), job_id))
            self._event(c, self._project_of_job(c, job_id), "attempt_cancelled", {"attempt_id": attempt_id})

    def request_pause(self, job_id: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE jobs SET pause_requested=1, updated_at=? WHERE id=?", (_now(), job_id))

    def pause_at_checkpoint(self, job_id: str) -> None:
        with self._tx() as c:
            row = c.execute("SELECT pause_requested FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row and row["pause_requested"]:
                c.execute("UPDATE jobs SET status='paused', updated_at=? WHERE id=?", (_now(), job_id))

    def set_backend_id(self, attempt_id: str, backend_id: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE attempts SET backend_id=? WHERE id=?", (backend_id, attempt_id))

    def job(self, job_id: str) -> dict:
        row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise ValueError(f"作业 {job_id} 不存在")
        return dict(row)

    def attempt(self, attempt_id: str) -> dict:
        row = self._conn.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
        if row is None:
            raise ValueError(f"尝试 {attempt_id} 不存在")
        return dict(row)

    def items_of_job(self, job_id: str) -> list[dict]:
        return [dict(r) for r in self._conn.execute("SELECT * FROM task_items WHERE job_id=?", (job_id,))]

    @staticmethod
    def _project_of_job(c, job_id: str) -> str:
        return c.execute("SELECT project_id FROM jobs WHERE id=?", (job_id,)).fetchone()["project_id"]

    # --- 唯一发布 ---

    def publish(
        self,
        project_id: str,
        attempt_id: str,
        item_id: str,
        slot: str,
        data: bytes,
        manifest: dict,
        upstreams: Sequence[str] = (),
        request_key: str | None = None,
    ):
        _check_manifest_secrets(manifest)
        sha = hashlib.sha256(data).hexdigest()
        manifest_json = _canonical(manifest)
        with self._tx() as c:
            att = c.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if att is None:
                raise PublishRejected("尝试不存在")
            job = c.execute("SELECT * FROM jobs WHERE id=?", (att["job_id"],)).fetchone()
            if job["project_id"] != project_id:
                raise PublishRejected("尝试不属于该项目")
            item = c.execute("SELECT * FROM task_items WHERE id=?", (item_id,)).fetchone()
            if item is None or item["job_id"] != att["job_id"]:
                raise PublishRejected("子项不属于该尝试的作业")
            if att["cancelled"]:
                return PublishOutcome("rejected_cancelled", None, "尝试已取消，迟到结果不发布")
            if att["status"] != "running":
                return PublishOutcome("rejected_late", None, f"尝试状态 {att['status']}，不接受迟到结果")
            if att["lease_expires_at"] is not None and time.time() > att["lease_expires_at"]:
                return PublishOutcome("rejected_late", None, "设备租约过期，迟到结果不发布")

            existing = c.execute(
                "SELECT * FROM artifact_revisions WHERE project_id=? AND task_item_id=? AND output_slot=?",
                (project_id, item_id, slot),
            ).fetchone()
            if existing is not None:
                if existing["blob_sha256"] == sha and existing["manifest_json"] == manifest_json:
                    return PublishOutcome("duplicate", existing["id"], "相同结果已发布，返回既有版本")
                self._event(c, project_id, "publish_conflict", {
                    "item_id": item_id, "slot": slot, "existing": existing["id"], "incoming_sha": sha,
                }, task_id=item_id, attempt_id=attempt_id)
                return PublishOutcome("conflict", existing["id"], "槽位已有不同结果，记录冲突不覆盖")

            blob_path = self.blob_root / sha[:2] / f"{sha}.bin"
            if not blob_path.exists():
                atomic_write(blob_path, data)
            if sha256_file(blob_path) != sha:
                raise CorruptArtifactError("写入后校验失败")
            c.execute("INSERT OR IGNORE INTO blobs VALUES(?,?,?)", (sha, str(blob_path), len(data)))
            artifact_id = new_id("art")
            c.execute(
                "INSERT INTO artifact_revisions(id,project_id,branch,object_id,task_item_id,output_slot,blob_sha256,manifest_json,corrupt,created_at) VALUES(?,?,?,?,?,?,?,?,0,?)",
                (artifact_id, project_id, item["branch"], item["object_id"], item_id, slot, sha, manifest_json, _now()),
            )
            for u in upstreams:
                c.execute("INSERT OR IGNORE INTO dependencies VALUES(?,?,?)", (artifact_id, u, "consumes"))
            if request_key:
                c.execute("INSERT OR REPLACE INTO cache_keys VALUES(?,?,?)", (project_id, request_key, artifact_id))
            self._event(c, project_id, "artifact_published", {
                "artifact_id": artifact_id, "object_id": item["object_id"], "slot": slot, "sha256": sha,
            }, task_id=item_id, attempt_id=attempt_id)

            required = set(json.loads(item["required_slots"]))
            published = {r["output_slot"] for r in c.execute(
                "SELECT output_slot FROM artifact_revisions WHERE task_item_id=?", (item_id,))}
            if required <= published:
                c.execute("UPDATE task_items SET status='succeeded' WHERE id=?", (item_id,))
                self._event(c, project_id, "item_succeeded", {"item_id": item_id}, task_id=item_id)
                statuses = [r["status"] for r in c.execute("SELECT status FROM task_items WHERE job_id=?", (job["id"],))]
                if all(s == "succeeded" for s in statuses):
                    c.execute("UPDATE jobs SET status='succeeded', updated_at=? WHERE id=?", (_now(), job["id"]))
                    self._event(c, project_id, "job_succeeded", {"job_id": job["id"]})
            return PublishOutcome("published", artifact_id)

    # --- 产物读取与完整性 ---

    def _artifact_row(self, artifact_id: str) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM artifact_revisions WHERE id=?", (artifact_id,)).fetchone()
        if row is None:
            raise ValueError(f"产物版本 {artifact_id} 不存在")
        return row

    def blob_path(self, artifact_id: str) -> Path:
        row = self._artifact_row(artifact_id)
        blob = self._conn.execute("SELECT path FROM blobs WHERE sha256=?", (row["blob_sha256"],)).fetchone()
        return Path(blob["path"])

    def read_artifact(self, artifact_id: str) -> bytes:
        row = self._artifact_row(artifact_id)
        path = self.blob_path(artifact_id)
        if not path.exists():
            self._mark_corrupt(artifact_id)
            raise CorruptArtifactError(f"产物 {artifact_id} 内容文件缺失")
        if sha256_file(path) != row["blob_sha256"]:
            self._mark_corrupt(artifact_id)
            raise CorruptArtifactError(f"产物 {artifact_id} 哈希不符")
        return path.read_bytes()

    def artifact_manifest(self, artifact_id: str) -> dict:
        return json.loads(self._artifact_row(artifact_id)["manifest_json"])

    def artifacts_of_object(self, project_id: str, object_id: str) -> list[dict]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM artifact_revisions WHERE project_id=? AND object_id=? ORDER BY created_at",
            (project_id, object_id),
        )]

    def _mark_corrupt(self, artifact_id: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE artifact_revisions SET corrupt=1 WHERE id=?", (artifact_id,))

    # --- 选择 / 回滚 / 失效 ---

    def select(self, project_id: str, branch: str, object_id: str, artifact_id: str, *, operation_id: str, expected_revision: int) -> dict:
        def fn(c):
            art = c.execute("SELECT id FROM artifact_revisions WHERE id=? AND project_id=?", (artifact_id, project_id)).fetchone()
            if art is None:
                raise ValueError(f"产物版本 {artifact_id} 不存在")
            c.execute(
                "INSERT INTO selections VALUES(?,?,?,?) ON CONFLICT(project_id,branch,object_id) DO UPDATE SET artifact_id=excluded.artifact_id",
                (project_id, branch, object_id, artifact_id),
            )
            return {"selected": artifact_id, "object_id": object_id, "branch": branch}

        return self.command(project_id, operation_id, expected_revision, fn)

    def rollback(self, project_id: str, branch: str, object_id: str, artifact_id: str, *, operation_id: str, expected_revision: int) -> dict:
        """回滚 = 选择旧版本形成新的项目选择快照；不覆盖文件，不倒退日志。"""
        return self.select(project_id, branch, object_id, artifact_id, operation_id=operation_id, expected_revision=expected_revision)

    def stale_set(self, project_id: str, branch: str) -> set[str]:
        """过期是版本与当前分支快照的关系：直接上游被改选或上游自身过期则过期；不删除版本。"""
        sel: dict[str, str] = {}
        for r in self._conn.execute(
            "SELECT branch, object_id, artifact_id FROM selections WHERE project_id=? ORDER BY CASE branch WHEN 'shared' THEN 0 ELSE 1 END",
            (project_id,),
        ):
            if r["branch"] in (branch, "shared"):
                sel[r["object_id"]] = r["artifact_id"]
        arts = {r["id"]: dict(r) for r in self._conn.execute(
            "SELECT id, object_id, branch FROM artifact_revisions WHERE project_id=?", (project_id,))}
        deps: dict[str, set[str]] = {}
        for r in self._conn.execute("SELECT artifact_id, upstream_id FROM dependencies"):
            deps.setdefault(r["artifact_id"], set()).add(r["upstream_id"])
        relevant = {a for a, info in arts.items() if info["branch"] in (branch, "shared")}
        stale: set[str] = set()
        changed = True
        while changed:
            changed = False
            for a in relevant - stale:
                for u in deps.get(a, ()):
                    obj = arts[u]["object_id"] if u in arts else None
                    if u in stale or (obj is not None and obj in sel and sel[obj] != u):
                        stale.add(a)
                        changed = True
                        break
        return stale

    # --- 导出闭包 ---

    def _closure(self, roots: Iterable[str]) -> set[str]:
        deps: dict[str, set[str]] = {}
        for r in self._conn.execute("SELECT artifact_id, upstream_id FROM dependencies"):
            deps.setdefault(r["artifact_id"], set()).add(r["upstream_id"])
        seen: set[str] = set()
        stack = list(roots)
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            stack.extend(deps.get(node, ()))
        return seen

    def export_snapshot(self, project_id: str, branch: str, roots: Sequence[str], allow_stale: bool = False) -> ExportSnapshot:
        closure = self._closure(roots)
        if not allow_stale:
            stale = self.stale_set(project_id, branch)
            mixed = closure & stale
            if mixed:
                raise ConflictError(f"导出闭包含过期产物 {sorted(mixed)}；先重建或显式导出历史快照")
        for aid in closure:
            row = self._artifact_row(aid)
            if row["corrupt"]:
                raise CorruptArtifactError(f"导出闭包含损坏产物 {aid}")
        export_id = new_id("exp")
        with self._tx() as c:
            c.execute("INSERT INTO exports VALUES(?,?,?,?,?)", (export_id, project_id, branch, _canonical(sorted(closure)), _now()))
            self._event(c, project_id, "export_frozen", {"export_id": export_id, "artifacts": len(closure)})
        return ExportSnapshot(id=export_id, branch=Branch(branch), artifact_ids=frozenset(closure))

    # --- 事件 ---

    def _event(self, c, project_id: str, kind: str, payload: dict, run_id: str | None = None, task_id: str | None = None, attempt_id: str | None = None) -> int:
        seq = c.execute("SELECT COALESCE(MAX(seq),0)+1 AS s FROM events WHERE project_id=?", (project_id,)).fetchone()["s"]
        c.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?,?,?)",
            (project_id, seq, run_id, task_id, attempt_id, kind, _canonical(payload), _now()),
        )
        return seq

    def append_event(self, project_id: str, kind: str, payload: dict, **kw) -> int:
        with self._tx() as c:
            return self._event(c, project_id, kind, payload, **kw)

    def events_since(self, project_id: str, cursor: int) -> tuple[list[dict], int]:
        rows = self._conn.execute(
            "SELECT * FROM events WHERE project_id=? AND seq>? ORDER BY seq", (project_id, cursor)
        ).fetchall()
        events = [
            {"seq": r["seq"], "kind": r["kind"], "payload": json.loads(r["payload_json"]),
             "run_id": r["run_id"], "task_id": r["task_id"], "attempt_id": r["attempt_id"], "ts": r["created_at"]}
            for r in rows
        ]
        return events, (events[-1]["seq"] if events else cursor)

    # --- 请求缓存 ---

    @staticmethod
    def make_request_key(*, upstreams: Sequence[str], plugin_id: str, plugin_version: str, params: dict,
                         seed: int | None = None, workflow_version: str = "", prompt_version: str = "", runtime: str = "") -> str:
        payload = {
            "upstreams": sorted(upstreams), "plugin_id": plugin_id, "plugin_version": plugin_version,
            "params": params, "seed": seed, "workflow_version": workflow_version,
            "prompt_version": prompt_version, "runtime": runtime,
        }
        return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()

    def register_cache_key(self, project_id: str, request_key: str, artifact_id: str) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO cache_keys VALUES(?,?,?)", (project_id, request_key, artifact_id))

    def cache_lookup(self, project_id: str, request_key: str) -> str | None:
        row = self._conn.execute(
            "SELECT artifact_id FROM cache_keys WHERE project_id=? AND request_key=?", (project_id, request_key)
        ).fetchone()
        if row is None:
            return None
        aid = row["artifact_id"]
        art = self._artifact_row(aid)
        if art["corrupt"]:
            return None
        try:
            self.read_artifact(aid)  # 完整性校验；输出哈希不单独决定跳过
        except CorruptArtifactError:
            return None
        return aid

    # --- 恢复与对账 ---

    def recover(self, backend_query: Callable[[str], str] | None = None) -> list[str]:
        affected: list[str] = []
        with self._tx() as c:
            jobs = c.execute("SELECT * FROM jobs WHERE status IN ('running','queued')").fetchall()
            for job in jobs:
                atts = c.execute("SELECT * FROM attempts WHERE job_id=? AND status='running'", (job["id"],)).fetchall()
                for att in atts:
                    backend_status = None
                    if att["backend_id"] and backend_query is not None:
                        backend_status = backend_query(att["backend_id"])
                    c.execute(
                        "UPDATE attempts SET status='interrupted', backend_status=?, finished_at=? WHERE id=?",
                        (backend_status, _now(), att["id"]),
                    )
                c.execute("UPDATE jobs SET status='interrupted', updated_at=? WHERE id=?", (_now(), job["id"]))
                self._event(c, job["project_id"], "job_interrupted", {"job_id": job["id"]})
                affected.append(job["id"])
        return affected

    def orphan_blobs(self) -> list[str]:
        referenced = {r["path"] for r in self._conn.execute("SELECT path FROM blobs")}
        return sorted(str(p) for p in self.blob_root.rglob("*.bin") if str(p) not in referenced)


class PublishOutcome:
    __slots__ = ("status", "artifact_id", "detail")

    def __init__(self, status: str, artifact_id: str | None, detail: str = "") -> None:
        self.status = status
        self.artifact_id = artifact_id
        self.detail = detail

    def __repr__(self) -> str:
        return f"PublishOutcome({self.status!r}, {self.artifact_id!r})"