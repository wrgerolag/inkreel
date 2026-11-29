"""M2R-1 配置接线测试：create_app 按生效配置决定预设与插件清单；项目 pipeline.yml 可加载。"""
from pathlib import Path

from fastapi.testclient import TestClient

from inkreel.api.app import create_app
from inkreel.core.config import load_config

ROOT = Path(__file__).resolve().parents[1]


def test_project_pipeline_yml_loads():
    eff = load_config(ROOT / "pipeline.yml")
    assert eff.config.schema_version == 2
    assert eff.config.execution.preset == "development"
    assert eff.config.project.name == "雪夜灯客"
    assert eff.config.gates.always_confirm == ["S3", "C3", "V3"]


def test_development_config_registers_mocks(tmp_path):
    eff = load_config(ROOT / "pipeline.yml")
    app = create_app(data_root=tmp_path, config=eff)
    client = TestClient(app)
    plugins = client.get("/api/plugins").json()
    assert len(plugins) == 5
    assert all(p["dev_only"] for p in plugins)
    assert app.state.registry.allow_dev is True


def test_local_preset_excludes_mocks(tmp_path):
    cfg = tmp_path / "pipeline.yml"
    cfg.write_text(
        "schema_version: 2\nproject:\n  name: 本地项目\nexecution:\n  preset: local\nplugins: [ollama-llm]\n",
        encoding="utf-8",
    )
    app = create_app(data_root=tmp_path / "data", config=load_config(cfg))
    client = TestClient(app)
    plugins = client.get("/api/plugins").json()
    assert [p["id"] for p in plugins] == ["ollama-llm"]
    assert app.state.registry.allow_dev is False


def test_default_app_still_mock_development(tmp_path):
    app = create_app(data_root=tmp_path)
    client = TestClient(app)
    r = client.post("/api/projects", json={"novel_text": "第一章 雪夜\n阿灯提灯独行。", "mode": "comic"})
    assert r.status_code == 200
    assert r.json()["mode"] == "comic"