"""审批门会话引擎：分步生成 → 暂停预览 → 建议 → 修订计划 → 确认 → 锁定 → 回滚。

会话状态由 ProjectDB 持久化（总体设计 v2.2 §3/§9）：每次状态变迁经幂等命令/选择
写库，进程崩溃或重启后从库重建步骤状态、版本、上下文与追踪。内核不含模型名，引擎
经注册表能力路由解析；mock 与真引擎 interchangeable。ArtifactStore 仅保留为构造签名
兼容与默认数据库路径锚点；产物文件与元数据的真源是 ProjectDB。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from .analysis import analyze_story
from .domain import AssetRevision, evolve_asset, affect_set, new_id
from .models import (
    Artifact,
    CharacterProfile,
    Chapter,
    Event,
    Manifest,
    Shot,
    StepState,
    StoryAnalysis,
)
from .parse import parse_txt
from .pipeline import StepDef, steps_for
from .projectdb import ProjectDB
from .registry import Registry
from .screenplay import generate_script, generate_storyboard
from .state import transition
from .store import ArtifactStore


@dataclass
class Version:
    n: int
    artifacts: list[Artifact]
    context_patch: dict
    params: dict


@dataclass(frozen=True)
class _StepMeta:
    object_prefix: str
    branch: str
    capability: str
    kind: str
    multi: bool = False


_SHARED = [
    _StepMeta("S0", "shared", "parse", "chapters"),
    _StepMeta("S1", "shared", "llm", "analysis"),
    _StepMeta("S2", "shared", "llm", "script"),
    _StepMeta("S3", "shared", "llm", "shots"),
    _StepMeta("S4", "shared", "llm", "assets"),
    _StepMeta("S5", "shared", "image.anime", "panels", multi=True),
]
_COMIC_BRANCH = [
    _StepMeta("C1", "comic", "typeset", "pages", multi=True),
    _StepMeta("C3", "comic", "typeset", "export"),
]
_VIDEO_BRANCH = [
    _StepMeta("V1", "video", "video", "clips", multi=True),
    _StepMeta("V3", "video", "video", "final"),
]
STEP_META: dict[str, _StepMeta] = {m.object_prefix: m for m in _SHARED + _COMIC_BRANCH + _VIDEO_BRANCH}


def _branch_of(step_id: str) -> str:
    return STEP_META[step_id].branch


class ProjectSession:
    """审批门会话。

    构造函数签名向后兼容：`ProjectSession(id, novel_text, mode, registry, store)`。
    可选 `db` 参数注入共享持久化实例（双分支场景）。省略时按 store 路径派生默认库。
    已存在的项目（同 id）自动从库中重建步骤状态、版本列表、上下文与追踪。
    """

    def __init__(
        self,
        id: str,
        novel_text: str,
        mode: str,
        registry: Registry,
        store: ArtifactStore,
        db: ProjectDB | None = None,
    ) -> None:
        self.id = id
        self.novel_text = novel_text
        self.mode = mode
        self.registry = registry
        self.store = store
        if db is None:
            db_path = store.root.parent / f"{id}.project.db"
            self.db = ProjectDB(db_path)
            self._owns_db = True
        else:
            self.db = db
            self._owns_db = False

        self.steps = steps_for(mode)
        self.cur = 0
        self.step_states: dict[str, StepState] = {s.id: StepState.DRAFT for s in self.steps}
        self.versions: dict[str, list[Version]] = {s.id: [] for s in self.steps}
        self.current_version: dict[str, int] = {s.id: 0 for s in self.steps}
        self.seed_offset: dict[str, int] = {s.id: 0 for s in self.steps}
        self.context: dict[str, Any] = {}
        self.trace: list[dict] = []
        self.pending_plan: dict | None = None

        self._ensure_project()
        self._restore()

    # --- 项目与元数据 ---

    @property
    def _meta_key(self) -> str:
        return f"session:{self.mode}"

    def _ensure_project(self) -> None:
        existing = self.db.get_meta(f"{self.id}:input")
        if existing is None:
            self.db.create_project(self.id, name=self.novel_text[:40], mode=self.mode)
            self.db.set_meta(f"{self.id}:input", {"novel_text": self.novel_text})
            self._persist_meta()
            self._log("system", f"项目创建（{self.mode} 模式），停在步骤 {self.steps[0].id} 审批门前")
        else:
            self.novel_text = existing.get("novel_text", self.novel_text)

    def _persist_meta(self) -> None:
        self.db.set_meta(self._meta_key, self._meta_dict())

    def _meta_dict(self) -> dict:
        return {
            "cur": self.cur,
            "step_states": {k: v.value for k, v in self.step_states.items()},
            "seed_offset": self.seed_offset,
            "pending_plan": self.pending_plan,
            "version_params": {sid: [v.params for v in vs] for sid, vs in self.versions.items() if vs},
        }

    def _restore(self) -> None:
        meta = self.db.get_meta(self._meta_key)
        for step in self.steps:
            jobs = self.db.jobs_of_project(self.id, kind=f"step:{step.id}")
            params_list = (meta or {}).get("version_params", {}).get(step.id, [])
            for i, job in enumerate(jobs):
                rows = self.db.artifacts_of_job(job["id"])
                if not rows:
                    continue
                arts = [self._artifact_view(r["id"]) for r in rows]
                patch = self._patch_for(step.id, arts)
                params = params_list[i] if i < len(params_list) else {"seed_offset": i}
                self.versions[step.id].append(Version(i + 1, arts, patch, params))

        selections = self.db.snapshot(self.id)["selections"]
        for step in self.steps:
            meta_info = STEP_META[step.id]
            if not meta_info.multi:
                objects = (step.id,)
            else:
                prefix = f"{step.id}:"
                objects = tuple(sorted(k for k in selections if k.startswith(prefix)))
            selected_aids = tuple(selections.get(obj) for obj in objects)
            if not objects or any(a is None for a in selected_aids):
                self.current_version[step.id] = 0
                continue
            for v in self.versions[step.id]:
                if tuple(a.id for a in v.artifacts) == selected_aids:
                    self.current_version[step.id] = v.n
                    break
            else:
                self.current_version[step.id] = 0

        for step in self.steps:
            n = self.current_version[step.id]
            if n > 0:
                self.context.update(self.versions[step.id][n - 1].context_patch)

        if meta is not None:
            self.cur = int(meta.get("cur", 0))
            for sid, st in meta.get("step_states", {}).items():
                if sid in self.step_states:
                    self.step_states[sid] = StepState(st)
            for sid, off in meta.get("seed_offset", {}).items():
                if sid in self.seed_offset:
                    self.seed_offset[sid] = int(off)
            self.pending_plan = meta.get("pending_plan")
        else:
            for step in self.steps:
                if self.current_version[step.id] > 0:
                    self.step_states[step.id] = StepState.LOCKED
            self.cur = next(
                (i for i, s in enumerate(self.steps) if self.step_states[s.id] != StepState.LOCKED),
                len(self.steps) - 1,
            )

        events, _ = self.db.events_since(self.id, 0)
        self.trace = [
            {"ts": e["ts"], "step": e["payload"].get("step", e["kind"]), "event": e["payload"].get("event", e["kind"])}
            for e in events
            if e["kind"] == "session_trace"
        ]

    # --- 辅助 ---

    def _object_ids_for(self, step_id: str) -> tuple[str, ...]:
        meta = STEP_META[step_id]
        if not meta.multi:
            return (step_id,)
        if step_id == "S5":
            n = len(self.context.get("shots", []))
        elif step_id == "C1":
            n = len(self.context.get("panels", []))
        elif step_id == "V1":
            n = len(self.context.get("panels", []))
        else:
            n = 0
        return tuple(f"{step_id}:{i}" for i in range(n))

    def _artifact_view(self, artifact_id: str) -> Artifact:
        info = self.db.artifact_info(artifact_id)
        manifest_dict = dict(json.loads(info["manifest_json"]))
        kind = manifest_dict.pop("kind", "artifact")
        try:
            manifest = Manifest(**manifest_dict)
        except TypeError:
            manifest = Manifest(plugin_id="unknown", plugin_version="0")
        return Artifact(
            id=artifact_id,
            kind=kind,
            path=str(self.db.blob_path(artifact_id)),
            sha256=info["blob_sha256"],
            manifest=manifest,
        )

    def _patch_for(self, step_id: str, arts: list[Artifact]) -> dict:
        if step_id == "S0":
            data = json.loads(self.db.read_artifact(arts[0].id).decode("utf-8"))
            return {"chapters": [Chapter(**c) for c in data]}
        if step_id == "S1":
            data = json.loads(self.db.read_artifact(arts[0].id).decode("utf-8"))
            events = [Event(**e) for e in data.get("events", [])]
            book = [CharacterProfile(**c) for c in data.get("character_book", [])]
            return {"analysis": StoryAnalysis(events=events, character_book=book)}
        if step_id == "S2":
            return {"script": self.db.read_artifact(arts[0].id).decode("utf-8")}
        if step_id == "S3":
            data = json.loads(self.db.read_artifact(arts[0].id).decode("utf-8"))
            return {"shots": [Shot(**s) for s in data]}
        if step_id == "S4":
            from .domain import AssetRevision
            data = json.loads(self.db.read_artifact(arts[0].id).decode("utf-8"))
            assets = []
            for a in data:
                assets.append(AssetRevision(
                    asset_id=a["asset_id"], revision=a.get("revision", 1),
                    kind=a.get("kind", "character"), name=a.get("name", ""),
                    reference_images=tuple(a.get("reference_images", ())),
                    style=a.get("style", ""), outfit_state=a.get("outfit_state", ""),
                ))
            return {"assets": assets}
        if step_id == "S5":
            return {"panels": arts}
        if step_id == "C1":
            return {"pages": arts}
        if step_id == "C3":
            return {"export": arts[0]}
        if step_id == "V1":
            return {"clips": arts}
        if step_id == "V3":
            return {"final": arts[0]}
        return {}

    def _log(self, step: str, event: str) -> None:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.trace.append({"ts": ts, "step": step, "event": event})
        self.db.append_event(self.id, "session_trace", {"step": step, "event": event})

    def current_step(self) -> StepDef:
        return self.steps[self.cur]

    # --- 发布管线 ---

    def _items_for(self, step: StepDef) -> list[tuple[str, list[str], str]]:
        meta = STEP_META[step.id]
        branch = meta.branch
        slot = meta.kind[:-1] if meta.multi and meta.kind.endswith("s") else meta.kind
        if not meta.multi:
            return [(step.id, [slot], branch)]
        if step.id == "S5":
            n = len(self.context.get("shots", []))
            return [(f"S5:{i}", ["image"], branch) for i in range(n)]
        if step.id == "C1":
            n = len(self.context.get("panels", []))
            return [(f"C1:{i}", ["page"], branch) for i in range(n)]
        if step.id == "V1":
            n = len(self.context.get("panels", []))
            return [(f"V1:{i}", ["clip"], branch) for i in range(n)]
        return []

    def _outputs(self, step: StepDef, offset: int):
        sid = step.id
        selections = self.db.snapshot(self.id)["selections"]

        def manifest(plugin_id, plugin_version, kind, **extra):
            m = {"plugin_id": plugin_id, "plugin_version": plugin_version, "params": {},
                 "seed": None, "upstream_hashes": [], "schema_version": 1, "kind": kind}
            m.update(extra)
            return m

        if sid == "S0":
            chapters = parse_txt(self.novel_text)
            raw = json.dumps([asdict(c) for c in chapters], ensure_ascii=False).encode("utf-8")
            yield "S0", "chapters", "chapters", raw, manifest("core-parse", "1.0", "chapters", params={"input_chars": len(self.novel_text)}), ()
        elif sid == "S1":
            llm = self.registry.resolve("llm")
            analysis = analyze_story(self.context.get("chapters", []), llm)
            raw = json.dumps(asdict(analysis), ensure_ascii=False).encode("utf-8")
            u = [selections.get("S0", "")]
            yield "S1", "analysis", "analysis", raw, manifest(llm.plugin_id, llm.plugin_version, "analysis", upstream_hashes=[x for x in u if x]), u
        elif sid == "S2":
            llm = self.registry.resolve("llm")
            script = generate_script(self.context.get("analysis") or StoryAnalysis(), llm)
            u = [selections.get("S1", "")]
            yield "S2", "script", "script", script.encode("utf-8"), manifest(llm.plugin_id, llm.plugin_version, "script", upstream_hashes=[x for x in u if x]), u
        elif sid == "S3":
            llm = self.registry.resolve("llm")
            analysis = self.context.get("analysis") or StoryAnalysis()
            shots = generate_storyboard(self.context.get("script", ""), analysis.character_book, llm)
            raw = json.dumps([asdict(sh) for sh in shots], ensure_ascii=False).encode("utf-8")
            u = [selections.get("S2", "")]
            yield "S3", "shots", "shots", raw, manifest(llm.plugin_id, llm.plugin_version, "shots", upstream_hashes=[x for x in u if x]), u
        elif sid == "S4":
            llm = self.registry.resolve("llm")
            analysis = self.context.get("analysis") or StoryAnalysis()
            assets_json = llm.complete(
                f"为以下角色生成视觉设定：{json.dumps([asdict(c) for c in analysis.character_book], ensure_ascii=False)}",
                schema={"kind": "assets"},
            )
            u = [selections.get("S1", "")]
            yield "S4", "assets", "assets", assets_json.encode("utf-8"), manifest(llm.plugin_id, llm.plugin_version, "assets", upstream_hashes=[x for x in u if x]), u
        elif sid == "S5":
            image = self.registry.resolve("image.anime")
            shots = self.context.get("shots", [])
            upstream = [selections.get("S3", "")]
            for i, shot in enumerate(shots):
                seed = i + offset
                data = image.generate(shot.description, (768, 1024), seed=seed)
                yield f"S5:{i}", "image", "panel", data, manifest(image.plugin_id, image.plugin_version, "panel", params={"size": [768, 1024]}, seed=seed, upstream_hashes=[x for x in upstream if x]), upstream
        elif sid == "C1":
            ts = self.registry.resolve("typeset")
            shots = self.context.get("shots", [])
            panels = self.context.get("panels", [])
            for i, (shot, panel) in enumerate(zip(shots, panels)):
                panel_bytes = self.db.read_artifact(panel.id)
                laid = ts.layout(panel_bytes, shot.dialogue)
                yield f"C1:{i}", "page", "page", laid, manifest(ts.plugin_id, ts.plugin_version, "page", upstream_hashes=[panel.sha256]), (panel.id,)
        elif sid == "C3":
            ts = self.registry.resolve("typeset")
            pages = self.context.get("pages", [])
            page_bytes = [self.db.read_artifact(p.id) for p in pages]
            blob = ts.export_pdf(page_bytes, metadata={"mode": self.mode, "page_count": len(pages)})
            yield "C3", "export", "export", blob, manifest(ts.plugin_id, ts.plugin_version, "export", params={"mode": self.mode, "format": "pdf"}, upstream_hashes=[p.sha256 for p in pages]), tuple(p.id for p in pages)
        elif sid == "V1":
            video = self.registry.resolve("video")
            tts = self.registry.resolve("tts")
            panels = self.context.get("panels", [])
            shots = self.context.get("shots", [])
            for i, panel in enumerate(panels):
                shot = shots[i] if i < len(shots) else None
                duration = (shot.duration if shot and shot.duration > 0 else 5.0)
                data = video.animate(self.db.read_artifact(panel.id), duration, "zoompan")
                audio_data = b""
                audio_duration = 0.0
                if shot and shot.dialogue:
                    text = " ".join(shot.dialogue)
                    audio_duration = tts.dry_run_duration(text, "default")
                    audio_data = tts.synthesize(text, "default")
                yield f"V1:{i}", "clip", "clip", data + audio_data, manifest(
                    video.plugin_id, video.plugin_version, "clip",
                    params={"duration_s": duration, "audio_duration_s": audio_duration, "motion": "zoompan"},
                    seed=i + offset, upstream_hashes=[panel.sha256],
                ), (panel.id,)
        elif sid == "V3":
            video = self.registry.resolve("video")
            clips = self.context.get("clips", [])
            shots = self.context.get("shots", [])
            clip_bytes = [self.db.read_artifact(c.id) for c in clips]
            subtitles = []
            for i, shot in enumerate(shots):
                if shot.dialogue:
                    subtitles.append({"index": i, "text": " ".join(shot.dialogue)})
            blob = video.concat(clip_bytes, transitions=[{"type": "fade", "duration": 0.5}])
            meta_blob = json.dumps({
                "format": "mock-mp4-composite",
                "clip_count": len(clip_bytes),
                "subtitles": subtitles,
                "transitions": [{"type": "fade", "duration": 0.5}],
            }, ensure_ascii=False).encode("utf-8")
            yield "V3", "final", "final", meta_blob + blob, manifest(
                video.plugin_id, video.plugin_version, "final",
                params={"mode": self.mode, "format": "mp4", "subtitle_count": len(subtitles)},
                upstream_hashes=[c.sha256 for c in clips],
            ), tuple(c.id for c in clips)
        else:
            raise ValueError(f"未知步骤 {sid}")

    def _plugin_id_for(self, step: StepDef) -> str:
        cap = STEP_META[step.id].capability
        if cap == "parse":
            return "core-parse"
        return self.registry.resolve(cap).plugin_id

    def _run_step(self, step: StepDef) -> list[tuple[str, str]]:
        sid = step.id
        offset = self.seed_offset[sid]
        items = self._items_for(step)
        if not items:
            raise ValueError(f"步骤 {sid} 无可发布对象")
        plugin_id = self._plugin_id_for(step)
        job_id = self.db.create_job(self.id, f"step:{sid}", items)
        attempt_id = self.db.start_attempt(job_id, plugin_id)
        item_by_object = {it["object_id"]: it["id"] for it in self.db.items_of_job(job_id)}
        published: list[tuple[str, str]] = []
        try:
            for obj, slot, kind, data, manifest_dict, upstreams in self._outputs(step, offset):
                upstreams_clean = [u for u in upstreams if u]
                request_key = self.db.make_request_key(
                    upstreams=upstreams_clean, plugin_id=manifest_dict["plugin_id"],
                    plugin_version=manifest_dict["plugin_version"], params=manifest_dict.get("params", {}),
                    seed=manifest_dict.get("seed"),
                )
                outcome = self.db.publish(
                    self.id, attempt_id, item_by_object[obj], slot, data, manifest_dict,
                    upstreams=upstreams_clean, request_key=request_key,
                )
                if outcome.status in ("published", "duplicate"):
                    published.append((obj, outcome.artifact_id))
                else:
                    raise RuntimeError(f"发布被拒绝：{outcome.detail}")
        except BaseException:
            self.db.finish_attempt(attempt_id, "failed")
            raise
        self.db.finish_attempt(attempt_id, "succeeded")
        return published

    # --- 公开流程 ---

    def run_current(self) -> dict:
        step = self.current_step()
        src = self.step_states[step.id]
        self.step_states[step.id] = transition(src, StepState.GENERATING)
        self._log(step.id, f"生成中（{step.name}）")
        try:
            published = self._run_step(step)
        except BaseException:
            self.step_states[step.id] = src
            raise
        branch = _branch_of(step.id)
        for obj, aid in published:
            op_id = new_id("op")
            self.db.select(self.id, branch, obj, aid, operation_id=op_id, expected_revision=self.db.revision(self.id))
        arts = [self._artifact_view(aid) for _, aid in published]
        patch = self._patch_for(step.id, arts)
        self.context.update(patch)
        version = Version(
            n=len(self.versions[step.id]) + 1,
            artifacts=arts,
            context_patch=patch,
            params={"seed_offset": self.seed_offset[step.id]},
        )
        self.versions[step.id].append(version)
        self.current_version[step.id] = version.n
        self.step_states[step.id] = transition(StepState.GENERATING, StepState.PREVIEW)
        self._persist_meta()
        self._log(step.id, f"生成完成 → 审批门暂停（版本 v{version.n}，产物 {len(arts)} 件）")
        return self.snapshot()

    def feedback(self, text: str) -> dict:
        step = self.current_step()
        if self.step_states[step.id] != StepState.PREVIEW:
            raise ValueError("仅预览（PREVIEW）状态可提交建议")
        llm = self.registry.resolve("llm")
        plan = json.loads(llm.complete(f"为以下建议生成修订计划：{text}", schema={"kind": "plan"}))
        self.pending_plan = plan
        self.step_states[step.id] = transition(StepState.PREVIEW, StepState.REVISING)
        self._persist_meta()
        self._log(step.id, f"用户建议 → {text}；已生成修订计划，等待确认（两段式）")
        return plan

    def confirm(self) -> dict:
        step = self.current_step()
        if self.step_states[step.id] != StepState.REVISING or self.pending_plan is None:
            raise ValueError("无待确认的修订计划")
        self._log(step.id, "用户确认 → 执行修订计划（bump seed，缓存跳过其余）")
        self.seed_offset[step.id] += 1
        self.pending_plan = None
        return self.run_current()

    def lock(self) -> dict:
        step = self.current_step()
        self.step_states[step.id] = transition(self.step_states[step.id], StepState.LOCKED)
        if self.cur < len(self.steps) - 1:
            self.cur += 1
        op_id = new_id("op")

        def fn(c):
            c.execute(
                "INSERT OR REPLACE INTO meta VALUES(?,?)",
                (self._meta_key, json.dumps(self._meta_dict(), ensure_ascii=False, sort_keys=True)),
            )
            return {"locked": step.id}

        self.db.command(self.id, op_id, self.db.revision(self.id), fn)
        self._log(step.id, "审批通过 → 锁定，解锁下一步")
        return self.snapshot()

    def rollback(self, step_id: str, version_n: int) -> dict:
        if step_id not in self.versions:
            raise ValueError(f"未知步骤 {step_id}")
        versions = self.versions[step_id]
        if not 1 <= version_n <= len(versions):
            raise ValueError(f"版本 {version_n} 不存在（共 {len(versions)} 版）")
        version = versions[version_n - 1]
        branch = _branch_of(step_id)
        objects = self._object_ids_for(step_id)
        if len(objects) != len(version.artifacts):
            raise ValueError(f"回滚对象数与版本产物数不一致（{len(objects)} vs {len(version.artifacts)}）")
        for obj, art in zip(objects, version.artifacts):
            op_id = new_id("op")
            self.db.select(self.id, branch, obj, art.id, operation_id=op_id, expected_revision=self.db.revision(self.id))
        self.context.update(version.context_patch)
        self.current_version[step_id] = version_n
        self.step_states[step_id] = StepState.PREVIEW
        self.cur = next(i for i, s in enumerate(self.steps) if s.id == step_id)
        self.pending_plan = None
        self._persist_meta()
        self._log(step_id, f"回滚到版本 v{version_n}（恢复上下文，重新置于审批门）")
        return self.snapshot()

    # --- 资产演化与失效集 ---

    def evolve_asset(self, asset_id: str, **updates: str) -> dict:
        """演化资产：创建新版本并更新上下文。失效集可确定（只改单个目标）。"""
        assets = self.context.get("assets", [])
        target = next((a for a in assets if a.asset_id == asset_id), None)
        if target is None:
            raise ValueError(f"资产 {asset_id} 不存在于当前上下文")
        new_asset = evolve_asset(target, **updates)
        new_assets = [new_asset if a.asset_id == asset_id else a for a in assets]
        self.context["assets"] = new_assets
        self._log("S4", f"资产 {asset_id} 演化到 v{new_asset.revision}（{updates}）")
        return {
            "asset": {"asset_id": new_asset.asset_id, "revision": new_asset.revision, "ref": new_asset.ref},
            "affect_set": sorted(self.affect_set(asset_id)),
        }

    def affect_set(self, asset_id: str) -> frozenset[str]:
        """计算资产演化失效集：消费了该 asset_id 且当前仍指向旧版本的产物。"""
        assets = self.context.get("assets", [])
        target = next((a for a in assets if a.asset_id == asset_id), None)
        if target is None:
            return frozenset()
        old_ref = f"{asset_id}@{target.revision}"
        deps = {}
        for r in self.db._conn.execute("SELECT artifact_id, upstream_id FROM dependencies"):
            deps.setdefault(r["artifact_id"], set()).add(r["upstream_id"])
        asset_artifact = next(
            (a.id for a in self.context.get("panels", [])
             if any(u.startswith(f"asset:{asset_id}@") for u in deps.get(a.id, ()))),
            None,
        )
        consumers: set[str] = set()
        for art_id, ups in deps.items():
            for u in ups:
                if u.startswith(f"asset:{asset_id}@"):
                    consumers.add(art_id)
                    break

        def current_ref(art_id: str) -> str:
            for u in deps.get(art_id, ()):
                if u.startswith(f"asset:{asset_id}@"):
                    return u
            return ""

        return affect_set(consumers, old_ref, current_ref)

    # --- 快照 ---

    def snapshot(self) -> dict:
        def art_view(a: Artifact) -> dict:
            return {"id": a.id, "kind": a.kind, "sha256": a.sha256, "url": f"/api/artifacts/{a.id}"}

        panels = [art_view(a) for a in self.context.get("panels", [])]
        shots = self.context.get("shots", [])
        chapters = self.context.get("chapters", [])
        analysis = self.context.get("analysis") or StoryAnalysis()
        return {
            "id": self.id,
            "mode": self.mode,
            "novel_text": self.novel_text,
            "cur": self.cur,
            "current_step_id": self.current_step().id,
            "steps": [
                {
                    "id": s.id,
                    "name": s.name,
                    "desc": s.desc,
                    "kind": s.kind,
                    "state": self.step_states[s.id].value,
                    "version_count": len(self.versions[s.id]),
                    "current_version": self.current_version[s.id],
                }
                for s in self.steps
            ],
            "preview": {
                "chapters": [
                    {"id": c.id, "title": c.title, "index": c.index, "chars": len(c.text)}
                    for c in chapters
                ],
                "events": [asdict(e) for e in analysis.events],
                "character_book": [asdict(c) for c in analysis.character_book],
                "script": self.context.get("script"),
                "shots": [
                    {"id": sh.id, "description": sh.description, "dialogue": sh.dialogue, "duration": sh.duration}
                    for sh in shots
                ],
                "assets": [
                    {"asset_id": a.asset_id, "revision": a.revision, "kind": a.kind, "name": a.name,
                     "style": a.style, "outfit_state": a.outfit_state}
                    for a in self.context.get("assets", [])
                ],
                "panels": panels,
                "export": art_view(self.context["export"]) if self.context.get("export") else None,
                "final": art_view(self.context["final"]) if self.context.get("final") else None,
            },
            "pending_plan": self.pending_plan,
            "trace": self.trace,
        }

    def close(self) -> None:
        if self._owns_db:
            self.db.close()
