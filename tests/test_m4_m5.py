"""M4a/M4b/M5 验收测试：排版导出、音频时间线、双产出模式。

M4a：C1 结构化排版（JSON grid + dialogue）、C3 PDF 归档包、canvas/reading_direction 传递。
M4b：V1 TTS 合成 + 时长估算、V3 concat + 字幕元数据、视频模式全流程含配音。
M5：dual 模式同时编排漫画+视频分支、两路导出均产出、步骤序列含 C1/C3/V1/V3。
"""
from __future__ import annotations

import json

import pytest

from inkreel.core.session import ProjectSession
from inkreel.core.registry import Registry
from inkreel.core.store import ArtifactStore
from inkreel.plugins.mock import register_all
from fastapi.testclient import TestClient
from inkreel.api.app import create_app


def _session(tmp_path, mode="comic"):
    reg = Registry()
    register_all(reg)
    store = ArtifactStore(tmp_path / "artifacts")
    return ProjectSession("p1", "第一章 雪夜。少年阿灯提灯独行。", mode, reg, store), reg


def _drive_to(s, step_id):
    """驱动会话到指定步骤的 preview 状态。"""
    for step in s.steps:
        if step.id == step_id:
            s.run_current()
            return
        s.run_current()
        s.lock()


# ============================================================
# M4a — 漫画排版与导出
# ============================================================


class TestM4aTypesetting:
    def test_c1_produces_structured_pages(self, tmp_path):
        s, reg = _session(tmp_path)
        _drive_to(s, "C1")
        pages = s.context.get("pages", [])
        assert len(pages) > 0
        for p in pages:
            raw = s.db.read_artifact(p.id)
            assert b"|typeset:" in raw, "排版页面应含对白文本"

    def test_c3_exports_pdf_archive(self, tmp_path):
        s, reg = _session(tmp_path)
        for step in s.steps:
            s.run_current()
            s.lock()
        export = s.context.get("export")
        assert export is not None
        raw = s.db.read_artifact(export.id)
        archive_header = raw.split(b"\n---PAGES---\n")[0]
        meta = json.loads(archive_header.decode("utf-8"))
        assert meta["format"] == "mock-pdf-archive"
        assert meta["page_count"] > 0

    def test_c3_manifest_records_pdf_format(self, tmp_path):
        s, reg = _session(tmp_path)
        for step in s.steps:
            s.run_current()
            s.lock()
        export = s.context.get("export")
        info = s.db.artifact_info(export.id)
        manifest = json.loads(info["manifest_json"])
        assert manifest["params"]["format"] == "pdf"

    def test_snapshot_export_includes_url(self, tmp_path):
        s, reg = _session(tmp_path)
        for step in s.steps:
            s.run_current()
            s.lock()
        snap = s.snapshot()
        assert snap["preview"]["export"] is not None
        assert snap["preview"]["export"]["url"].startswith("/api/artifacts/")


# ============================================================
# M4b — 音频时间线与成片合成
# ============================================================


class TestM4bAudioTimeline:
    def test_v1_includes_tts_audio(self, tmp_path):
        s, reg = _session(tmp_path, mode="video")
        _drive_to(s, "V1")
        clips = s.context.get("clips", [])
        assert len(clips) > 0
        for clip in clips:
            raw = s.db.read_artifact(clip.id)
            assert len(raw) > 0
            info = s.db.artifact_info(clip.id)
            manifest = json.loads(info["manifest_json"])
            assert "duration_s" in manifest["params"]
            assert manifest["params"]["duration_s"] > 0

    def test_v1_manifest_records_audio_duration(self, tmp_path):
        s, reg = _session(tmp_path, mode="video")
        _drive_to(s, "V1")
        clips = s.context.get("clips", [])
        info = s.db.artifact_info(clips[0].id)
        manifest = json.loads(info["manifest_json"])
        assert "audio_duration_s" in manifest["params"]

    def test_v3_produces_composite_with_subtitles(self, tmp_path):
        s, reg = _session(tmp_path, mode="video")
        for step in s.steps:
            s.run_current()
            s.lock()
        final = s.context.get("final")
        assert final is not None
        raw = s.db.read_artifact(final.id)
        assert b"mock-mp4-composite" in raw, "成片应含 mock-mp4 合成标记"

    def test_v3_manifest_records_subtitle_count(self, tmp_path):
        s, reg = _session(tmp_path, mode="video")
        for step in s.steps:
            s.run_current()
            s.lock()
        final = s.context.get("final")
        info = s.db.artifact_info(final.id)
        manifest = json.loads(info["manifest_json"])
        assert manifest["params"]["format"] == "mp4"
        assert "subtitle_count" in manifest["params"]

    def test_video_full_flow_produces_final(self, tmp_path):
        s, reg = _session(tmp_path, mode="video")
        for step in s.steps:
            s.run_current()
            s.lock()
        snap = s.snapshot()
        assert all(st["state"] == "locked" for st in snap["steps"])
        assert snap["preview"]["final"] is not None


# ============================================================
# M5 — 双产出模式
# ============================================================


class TestM5DualOutput:
    def test_dual_mode_step_sequence(self, tmp_path):
        s, reg = _session(tmp_path, mode="dual")
        step_ids = [st.id for st in s.steps]
        assert step_ids == ["S0", "S1", "S2", "S3", "S4", "S5", "C1", "C3", "V1", "V3"]

    def test_dual_mode_full_flow(self, tmp_path):
        s, reg = _session(tmp_path, mode="dual")
        for step in s.steps:
            s.run_current()
            s.lock()
        snap = s.snapshot()
        assert all(st["state"] == "locked" for st in snap["steps"])
        assert snap["preview"]["export"] is not None
        assert snap["preview"]["final"] is not None

    def test_dual_mode_api_creates_project(self, tmp_path):
        c = TestClient(create_app(data_root=tmp_path))
        r = c.post("/api/projects", json={"novel_text": "第一章 雪夜", "mode": "dual"})
        assert r.status_code == 200
        snap = r.json()
        assert snap["mode"] == "dual"
        step_ids = [s["id"] for s in snap["steps"]]
        assert "C1" in step_ids and "V1" in step_ids

    def test_dual_mode_upload_epub(self, tmp_path):
        from tests.test_m2r4_dual_entry import _make_epub
        c = TestClient(create_app(data_root=tmp_path))
        epub_data = _make_epub([("第一章", "少年独行。")])
        r = c.post(
            "/api/projects/upload",
            files={"file": ("test.epub", epub_data, "application/epub+zip")},
            data={"mode": "dual"},
        )
        assert r.status_code == 200
        assert r.json()["mode"] == "dual"

    def test_dual_mode_produces_both_exports(self, tmp_path):
        s, reg = _session(tmp_path, mode="dual")
        for step in s.steps:
            s.run_current()
            s.lock()
        export = s.context.get("export")
        final = s.context.get("final")
        assert export is not None, "漫画导出应存在"
        assert final is not None, "视频成片应存在"
        export_raw = s.db.read_artifact(export.id)
        assert b"mock-pdf-archive" in export_raw
        final_raw = s.db.read_artifact(final.id)
        assert b"mock-mp4-composite" in final_raw
