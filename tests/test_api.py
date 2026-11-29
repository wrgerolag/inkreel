"""FastAPI 集成测试：审批门全流程、WebSocket 推送、产物服务、插件列表、错误码。"""
from fastapi.testclient import TestClient

from inkreel.api.app import create_app

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def make_client(tmp_path):
    return TestClient(create_app(data_root=tmp_path))


def create_project(client, mode="comic"):
    r = client.post("/api/projects", json={"novel_text": "雪夜，少年阿灯提灯独行。", "mode": mode})
    assert r.status_code == 200
    return r.json()["id"]


def test_full_gate_flow(tmp_path):
    c = make_client(tmp_path)
    pid = create_project(c)

    r = c.post(f"/api/projects/{pid}/run")   # S0 导入解析
    assert r.json()["steps"][0]["state"] == "preview"
    assert len(r.json()["preview"]["chapters"]) >= 1

    r = c.post(f"/api/projects/{pid}/feedback", json={"text": "章节切细一点"})
    assert r.json()["regenerate"] is True

    r = c.post(f"/api/projects/{pid}/confirm")
    assert r.json()["steps"][0]["version_count"] == 2

    r = c.post(f"/api/projects/{pid}/lock")
    assert r.json()["steps"][0]["state"] == "locked"
    assert r.json()["cur"] == 1

    for _ in range(4):                       # S1/S2/S3/S4 共享前段
        c.post(f"/api/projects/{pid}/run")
        c.post(f"/api/projects/{pid}/lock")
    r = c.post(f"/api/projects/{pid}/run")   # S5 画面
    panels = r.json()["preview"]["panels"]
    assert len(panels) > 0
    s5_idx = next(i for i, st in enumerate(r.json()["steps"]) if st["id"] == "S5")

    aid = panels[0]["id"]
    r = c.get(f"/api/artifacts/{aid}")
    assert r.status_code == 200
    assert r.content[:8] == PNG_MAGIC

    c.post(f"/api/projects/{pid}/feedback", json={"text": "重抽"})
    c.post(f"/api/projects/{pid}/confirm")   # S5 v2
    r = c.post(f"/api/projects/{pid}/rollback", json={"step_id": "S5", "version": 1})
    assert r.json()["steps"][s5_idx]["current_version"] == 1


def test_websocket_pushes_on_action(tmp_path):
    c = make_client(tmp_path)
    pid = create_project(c)
    with c.websocket_connect(f"/ws/projects/{pid}") as ws:
        init = ws.receive_json()
        assert init["id"] == pid
        c.post(f"/api/projects/{pid}/run")
        msg = ws.receive_json()
        assert msg["steps"][0]["state"] == "preview"


def test_plugins_list(tmp_path):
    c = make_client(tmp_path)
    r = c.get("/api/plugins")
    caps = {p["capability"] for p in r.json()}
    assert {"llm", "image.anime", "tts", "typeset", "video"} <= caps


def test_unknown_project_404(tmp_path):
    c = make_client(tmp_path)
    assert c.get("/api/projects/nope").status_code == 404


def test_bad_mode_400(tmp_path):
    c = make_client(tmp_path)
    r = c.post("/api/projects", json={"novel_text": "x", "mode": "bad"})
    assert r.status_code == 400


def test_feedback_before_run_409(tmp_path):
    c = make_client(tmp_path)
    pid = create_project(c)
    r = c.post(f"/api/projects/{pid}/feedback", json={"text": "改"})
    assert r.status_code == 409
