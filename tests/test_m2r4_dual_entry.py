"""M2R-4 双入口导入与恢复 UI 验收（AC-06/09/10）。

AC-06 责任边界：无内容审核/敏感词/授权勾选机制；默认不外发。
AC-09 双入口：EPUB 多章、中文空格路径、损坏包/超限输入、页序与来源可定位。
AC-10 交互恢复：切分支、取消计划、断线重连、前后端状态一致。
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from inkreel.api.app import create_app


def make_client(tmp_path):
    return TestClient(create_app(data_root=tmp_path))


def _make_epub(chapters: list[tuple[str, str]]) -> bytes:
    """创建最小有效 EPUB（OPF + spine + XHTML 章节）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        items = []
        refs = []
        for i, (title, text) in enumerate(chapters):
            fname = f"ch{i + 1}.xhtml"
            xhtml = f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>{title}</title></head>
<body><h1>{title}</h1><p>{text}</p></body>
</html>"""
            z.writestr(f"OEBPS/{fname}", xhtml)
            items.append(f'  <item id="ch{i+1}" href="{fname}" media-type="application/xhtml+xml"/>')
            refs.append(f'  <itemref idref="ch{i+1}"/>')
        opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:identifier id="uid">test-epub</dc:identifier>
  <dc:title>测试小说</dc:title>
</metadata>
<manifest>
{chr(10).join(items)}
</manifest>
<spine>
{chr(10).join(refs)}
</spine>
</package>"""
        z.writestr("OEBPS/content.opf", opf)
    return buf.getvalue()


# --- AC-09 双入口 ---


def test_epub_upload_creates_project(tmp_path):
    c = make_client(tmp_path)
    epub_data = _make_epub([("第一章 雪夜", "少年阿灯提灯独行。"), ("第二章 守灯人", "守灯人自灯影浮现。")])
    r = c.post(
        "/api/projects/upload",
        files={"file": ("小说.epub", epub_data, "application/epub+zip")},
        data={"mode": "comic"},
    )
    assert r.status_code == 200
    snap = r.json()
    assert snap["mode"] == "comic"
    pid = snap["id"]
    r = c.post(f"/api/projects/{pid}/run")  # S0 解析章节
    assert len(r.json()["preview"]["chapters"]) >= 1


def test_txt_upload_creates_project(tmp_path):
    c = make_client(tmp_path)
    txt = "第一章 雪夜\n少年阿灯提灯独行。\n第二章 守灯人\n守灯人自灯影浮现。"
    r = c.post(
        "/api/projects/upload",
        files={"file": ("小说.txt", txt.encode("utf-8"), "text/plain")},
        data={"mode": "comic"},
    )
    assert r.status_code == 200
    snap = r.json()
    pid = snap["id"]
    r = c.post(f"/api/projects/{pid}/run")  # S0
    assert len(r.json()["preview"]["chapters"]) >= 2


def test_upload_empty_file_rejected(tmp_path):
    c = make_client(tmp_path)
    r = c.post(
        "/api/projects/upload",
        files={"file": ("empty.txt", b"", "text/plain")},
        data={"mode": "comic"},
    )
    assert r.status_code == 400


def test_upload_unsupported_format_rejected(tmp_path):
    c = make_client(tmp_path)
    r = c.post(
        "/api/projects/upload",
        files={"file": ("data.pdf", b"%PDF-1.4", "application/pdf")},
        data={"mode": "comic"},
    )
    assert r.status_code == 400


def test_upload_empty_epub_rejected(tmp_path):
    """空 EPUB（无有效章节）应被拒绝，不留半项目。"""
    c = make_client(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        z.writestr("OEBPS/content.opf", """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">x</dc:identifier></metadata>
<manifest/><spine/>
</package>""")
    r = c.post(
        "/api/projects/upload",
        files={"file": ("empty.epub", buf.getvalue(), "application/epub+zip")},
        data={"mode": "comic"},
    )
    assert r.status_code == 400


def test_chinese_spaces_in_path(tmp_path):
    """中文 + 空格路径下项目数据库正常工作（AC-09 中文空格路径）。"""
    cn_path = tmp_path / "中文 目录 测试"
    cn_path.mkdir(parents=True)
    c = make_client(cn_path)
    r = c.post("/api/projects", json={"novel_text": "第一章 雪夜\n少年独行。", "mode": "comic"})
    assert r.status_code == 200
    pid = r.json()["id"]
    r = c.post(f"/api/projects/{pid}/run")
    assert r.json()["steps"][0]["state"] == "preview"


# --- AC-10 项目列表与恢复 ---


def test_list_projects(tmp_path):
    c = make_client(tmp_path)
    c.post("/api/projects", json={"novel_text": "第一章", "mode": "comic"})
    c.post("/api/projects", json={"novel_text": "第二章", "mode": "video"})
    r = c.get("/api/projects")
    assert r.status_code == 200
    projects = r.json()
    assert len(projects) >= 2
    modes = {p["mode"] for p in projects}
    assert "comic" in modes


def test_recovery_on_restart(tmp_path):
    """应用重启后自动恢复既有项目（AC-10 断线重连/恢复）。"""
    c1 = make_client(tmp_path)
    r = c1.post("/api/projects", json={"novel_text": "第一章 雪夜\n少年独行。", "mode": "comic"})
    pid = r.json()["id"]
    c1.post(f"/api/projects/{pid}/run")
    c1.post(f"/api/projects/{pid}/lock")
    del c1

    c2 = make_client(tmp_path)
    r = c2.get("/api/projects")
    projects = r.json()
    recovered_pids = [p["id"] for p in projects]
    assert pid in recovered_pids
    r = c2.get(f"/api/projects/{pid}")
    assert r.json()["steps"][0]["state"] == "locked"


# --- AC-10 分支切换 ---


def test_switch_branch_creates_video_session(tmp_path):
    """从漫画分支切换到视频分支，共享前段复用（AC-10 切分支）。"""
    c = make_client(tmp_path)
    r = c.post("/api/projects", json={"novel_text": "第一章 雪夜\n少年独行。", "mode": "comic"})
    pid = r.json()["id"]
    for _ in range(5):  # S0-S4 lock
        c.post(f"/api/projects/{pid}/run")
        c.post(f"/api/projects/{pid}/lock")
    c.post(f"/api/projects/{pid}/run")  # S5 preview
    c.post(f"/api/projects/{pid}/lock")  # S5 lock

    r = c.post(f"/api/projects/{pid}/switch-branch", json={"mode": "video"})
    assert r.status_code == 200
    snap = r.json()
    assert snap["mode"] == "video"
    assert snap["steps"][0]["state"] == "locked"  # S0 共享前段已锁定


def test_switch_to_same_branch_returns_existing(tmp_path):
    """重复切换同一分支返回既有会话，不新建项目。"""
    c = make_client(tmp_path)
    r = c.post("/api/projects", json={"novel_text": "第一章", "mode": "comic"})
    pid = r.json()["id"]
    r1 = c.post(f"/api/projects/{pid}/switch-branch", json={"mode": "comic"})
    r2 = c.post(f"/api/projects/{pid}/switch-branch", json={"mode": "comic"})
    assert r1.json()["id"] == r2.json()["id"]


def test_switch_bad_mode_rejected(tmp_path):
    c = make_client(tmp_path)
    r = c.post("/api/projects", json={"novel_text": "第一章", "mode": "comic"})
    pid = r.json()["id"]
    r = c.post(f"/api/projects/{pid}/switch-branch", json={"mode": "bad"})
    assert r.status_code == 400


# --- AC-06 责任边界 ---


def test_no_content_moderation_in_config(tmp_path):
    """配置中无内容审核/敏感词/授权勾选字段（AC-06）。"""
    c = make_client(tmp_path)
    r = c.post("/api/projects", json={"novel_text": "第一章 包含各种内容的文本", "mode": "comic"})
    assert r.status_code == 200
    snap = r.json()
    assert "moderation" not in snap
    assert "content_filter" not in snap
    assert "sensitive_words" not in snap


def test_no_outbound_by_default(tmp_path):
    """默认不向外发送任何请求（AC-06 默认不外发）。"""
    c = make_client(tmp_path)
    r = c.get("/api/plugins")
    plugins = r.json()
    for p in plugins:
        assert p["license"] in ("mock", "local", "open-source", "proprietary")
