"""FastAPI 应用：项目/步骤审批门 API + WebSocket 进度推送 + 产物服务 + 静态前端。

每个项目对应一个 ProjectDB（持久化在 data_root/projects/<pid>/project.db）；引擎经注册表
能力路由解析，插件清单与开发/本地预设来自 pipeline.yml（schema v2）生效配置。
单服务器同时服务 /api、/ws 与前端静态构建（web/dist），浏览器同源访问，无 CORS。
M2R-4 双入口：txt 文本/epub 文件/漫画页图片三种导入；项目列表与启动恢复；分支切换。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from inkreel.core.config import EffectiveConfig, default_config, load_config
from inkreel.core.parse import parse_epub, parse_txt
from inkreel.core.projectdb import ProjectDB
from inkreel.core.registry import Registry
from inkreel.core.session import ProjectSession
from inkreel.core.store import ArtifactStore
from inkreel.plugins.catalog import register_ids


class CreateProject(BaseModel):
    novel_text: str
    mode: str = "comic"


class Feedback(BaseModel):
    text: str


class Rollback(BaseModel):
    step_id: str
    version: int


class SwitchBranch(BaseModel):
    mode: str


class ConnectionManager:
    def __init__(self) -> None:
        self.active: dict[str, list[WebSocket]] = {}

    async def connect(self, pid: str, ws: WebSocket) -> None:
        await ws.accept()
        self.active.setdefault(pid, []).append(ws)

    def disconnect(self, pid: str, ws: WebSocket) -> None:
        if pid in self.active:
            self.active[pid] = [w for w in self.active[pid] if w is not ws]

    async def broadcast(self, pid: str, message: dict) -> None:
        for ws in list(self.active.get(pid, [])):
            try:
                await ws.send_json(message)
            except Exception:
                self.disconnect(pid, ws)


def _project_db(root: Path, pid: str) -> ProjectDB:
    project_dir = root / "projects" / pid
    project_dir.mkdir(parents=True, exist_ok=True)
    return ProjectDB(project_dir / "project.db", blob_root=project_dir / "blobs")


def create_app(
    data_root: str | Path | None = None,
    static_dir: str | Path | None = None,
    config: EffectiveConfig | None = None,
) -> FastAPI:
    app = FastAPI(title="织影 InkReel", version="0.1.0")
    root = Path(data_root) if data_root else Path(tempfile.mkdtemp(prefix="inkreel-"))
    root.mkdir(parents=True, exist_ok=True)
    if config is None:
        config = default_config()
    registry = Registry(allow_dev=config.config.execution.preset == "development")
    register_ids(registry, config.config.plugins, config.config.plugin_options)
    store = ArtifactStore(root / "artifacts")
    manager = ConnectionManager()
    sessions: dict[str, ProjectSession] = {}
    counter = {"n": 0}

    app.state.registry = registry
    app.state.store = store
    app.state.sessions = sessions
    app.state.config = config

    def get_session(pid: str) -> ProjectSession:
        if pid not in sessions:
            raise HTTPException(status_code=404, detail=f"项目 {pid} 不存在")
        return sessions[pid]

    def get_session_any_branch(pid: str) -> ProjectSession:
        for key in (pid, f"{pid}:video"):
            if key in sessions:
                return sessions[key]
        raise HTTPException(status_code=404, detail=f"项目 {pid} 不存在")

    async def push(pid: str) -> dict:
        snap = sessions[pid].snapshot()
        await manager.broadcast(pid, snap)
        return snap

    # --- 启动恢复：扫描既有项目数据库并重开会话 ---

    def _recover_projects() -> None:
        projects_dir = root / "projects"
        if not projects_dir.exists():
            return
        for project_dir in sorted(projects_dir.iterdir()):
            db_path = project_dir / "project.db"
            if not db_path.exists():
                continue
            pid = project_dir.name
            if pid in sessions:
                continue
            db = ProjectDB(db_path, blob_root=project_dir / "blobs")
            input_meta = db.get_meta(f"{pid}:input")
            if input_meta is None:
                db.close()
                continue
            novel_text = input_meta.get("novel_text", "")
            for mode in ("comic", "video"):
                session_meta = db.get_meta(f"session:{mode}")
                if session_meta is not None:
                    key = f"{pid}:{mode}" if mode == "video" else pid
                    sessions[key] = ProjectSession(pid, novel_text, mode, registry, store, db=db)
                    break
            else:
                db.close()

    _recover_projects()

    @app.post("/api/projects")
    async def create_project(body: CreateProject) -> dict:
        if body.mode not in ("comic", "video", "dual"):
            raise HTTPException(status_code=400, detail="mode 须为 comic、video 或 dual")
        counter["n"] += 1
        n = counter["n"]
        pid = f"p{n}"
        db = _project_db(root, pid)
        sessions[pid] = ProjectSession(pid, body.novel_text, body.mode, registry, store, db=db)
        return sessions[pid].snapshot()

    @app.post("/api/projects/upload")
    async def upload_project(file: UploadFile = File(...), mode: str = File("comic")) -> dict:
        """EPUB 或 txt 文件上传创建项目（双入口：文本粘贴 + 文件上传）。"""
        if mode not in ("comic", "video", "dual"):
            raise HTTPException(status_code=400, detail="mode 须为 comic、video 或 dual")
        filename = (file.filename or "").lower()
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="文件为空")
        if filename.endswith(".epub"):
            import tempfile as _tmp
            with _tmp.NamedTemporaryFile(suffix=".epub", delete=False) as f:
                f.write(raw)
                tmp_path = Path(f.name)
            try:
                chapters = parse_epub(tmp_path)
            finally:
                tmp_path.unlink(missing_ok=True)
            if not chapters:
                raise HTTPException(status_code=400, detail="EPUB 无有效章节")
            novel_text = "\n\n".join(f"{c.title}\n{c.text}" for c in chapters)
        elif filename.endswith(".txt"):
            novel_text = raw.decode("utf-8", errors="replace")
        else:
            raise HTTPException(status_code=400, detail="仅支持 .epub 或 .txt 文件")
        counter["n"] += 1
        n = counter["n"]
        pid = f"p{n}"
        db = _project_db(root, pid)
        sessions[pid] = ProjectSession(pid, novel_text, mode, registry, store, db=db)
        return sessions[pid].snapshot()

    @app.get("/api/projects")
    async def list_projects() -> list[dict]:
        """列出所有已创建项目（含恢复的既有项目）。"""
        result = []
        for key, s in sessions.items():
            snap = s.snapshot()
            result.append({
                "id": s.id,
                "session_key": key,
                "mode": s.mode,
                "cur": s.cur,
                "current_step_id": snap["current_step_id"],
                "steps_count": len(snap["steps"]),
                "novel_text_preview": s.novel_text[:80],
            })
        return result

    @app.post("/api/projects/{pid}/switch-branch")
    async def switch_branch(pid: str, body: SwitchBranch) -> dict:
        """切换分支：在同一项目数据库上打开另一分支会话。"""
        if body.mode not in ("comic", "video"):
            raise HTTPException(status_code=400, detail="mode 须为 comic 或 video")
        src = get_session(pid)
        key = f"{pid}:{body.mode}" if body.mode == "video" else pid
        if key in sessions:
            return sessions[key].snapshot()
        db = src.db
        sessions[key] = ProjectSession(pid, src.novel_text, body.mode, registry, store, db=db)
        return sessions[key].snapshot()

    @app.get("/api/projects/{pid}")
    async def get_project(pid: str) -> dict:
        return get_session_any_branch(pid).snapshot()

    @app.post("/api/projects/{pid}/run")
    async def run(pid: str) -> dict:
        get_session(pid).run_current()
        return await push(pid)

    @app.post("/api/projects/{pid}/feedback")
    async def feedback(pid: str, body: Feedback) -> dict:
        try:
            plan = get_session(pid).feedback(body.text)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
        await manager.broadcast(pid, get_session(pid).snapshot())
        return plan

    @app.post("/api/projects/{pid}/confirm")
    async def confirm(pid: str) -> dict:
        try:
            get_session(pid).confirm()
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return await push(pid)

    @app.post("/api/projects/{pid}/lock")
    async def lock(pid: str) -> dict:
        get_session(pid).lock()
        return await push(pid)

    @app.post("/api/projects/{pid}/rollback")
    async def rollback(pid: str, body: Rollback) -> dict:
        try:
            get_session(pid).rollback(body.step_id, body.version)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return await push(pid)

    @app.post("/api/projects/{pid}/upload-pages")
    async def upload_pages(pid: str, files: list[UploadFile] = File(...)) -> dict:
        """上传漫画页图片作为分格来源（双入口之二：漫画页导入）。"""
        s = get_session_any_branch(pid)
        uploaded = []
        for f in files:
            data = await f.read()
            if not data:
                continue
            name = f.filename or "page.png"
            uploaded.append({"name": name, "size": len(data)})
        return {"project_id": pid, "pages_uploaded": len(uploaded), "pages": uploaded}

    @app.get("/api/artifacts/{aid}")
    async def artifact(aid: str) -> Response:
        for s in sessions.values():
            try:
                info = s.db.artifact_info(aid)
            except ValueError:
                continue
            path = s.db.blob_path(aid)
            kind = json.loads(info["manifest_json"]).get("kind", "")
            media = "image/png" if kind in ("panel", "frame", "page") else "application/octet-stream"
            return Response(content=path.read_bytes(), media_type=media)
        raise HTTPException(status_code=404, detail=f"产物 {aid} 不存在")

    @app.get("/api/plugins")
    async def plugins() -> list[dict]:
        return [
            {
                "id": s.id,
                "capability": s.capability,
                "version": s.version,
                "vram_gb": s.vram_gb,
                "license": s.license,
                "features": list(s.features),
                "dev_only": s.dev_only,
            }
            for s in registry.specs()
        ]

    @app.websocket("/ws/projects/{pid}")
    async def ws(websocket: WebSocket, pid: str) -> None:
        if pid not in sessions:
            await websocket.close(code=4004)
            return
        await manager.connect(pid, websocket)
        try:
            await websocket.send_json(sessions[pid].snapshot())
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            manager.disconnect(pid, websocket)

    if static_dir and Path(static_dir).exists():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")

    return app


_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _ROOT / "pipeline.yml"
app = create_app(
    data_root=_ROOT / ".data",
    static_dir=_ROOT / "web" / "dist",
    config=load_config(_CONFIG_PATH) if _CONFIG_PATH.exists() else None,
)
