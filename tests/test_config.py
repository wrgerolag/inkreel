"""M2R-1 配置测试（总体设计 v2.2 §7.1）：严格校验、分层合并、路径基准、生效快照。"""
from __future__ import annotations

import pytest

from inkreel.core.config import (
    ConfigError,
    deep_merge,
    load_config,
    preset_defaults,
)

MINIMAL = """\
schema_version: 2
project:
  name: 雪夜灯客
"""


def _write(tmp_path, text: str, name: str = "pipeline.yml"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_minimal_config_uses_defaults(tmp_path):
    eff = load_config(_write(tmp_path, MINIMAL))
    cfg = eff.config
    assert cfg.mode == "comic"
    assert cfg.execution.fps == 25
    assert cfg.execution.audio_sample_rate == 48000
    assert cfg.execution.max_attempts_per_object == 3
    assert cfg.execution.max_parallel_heavy == 1
    assert cfg.gates.auto_mode is False
    assert cfg.gates.always_confirm == ["S3", "C3", "V3"]
    assert cfg.canvas.comic.page_ratio == "3:4"
    assert cfg.canvas.video.ratio == "16:9"
    assert cfg.canvas.strategy == "reuse_when_fit"


def test_unknown_field_rejected_with_path(tmp_path):
    text = MINIMAL + "execution:\n  bogus_key: 1\n"
    with pytest.raises(ConfigError) as ei:
        load_config(_write(tmp_path, text))
    assert "execution.bogus_key" in str(ei.value)


def test_unknown_top_level_field_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, MINIMAL + "engines: {}\n"))


def test_invalid_enum_rejected(tmp_path):
    with pytest.raises(ConfigError) as ei:
        load_config(_write(tmp_path, MINIMAL + "mode: film\n"))
    assert "mode" in str(ei.value)


def test_null_only_for_nullable_fields(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, MINIMAL + "mode: null\n"))
    eff = load_config(_write(tmp_path, MINIMAL + "project:\n  name: x\n  id: null\n"))
    assert eff.config.project.id is None


def test_schema_version_must_be_2(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, "schema_version: 1\nproject:\n  name: x\n"))


def test_missing_project_name_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, "schema_version: 2\n"))


def test_deep_merge_maps_recursive():
    base = {"a": {"x": 1, "y": 2}, "keep": True}
    override = {"a": {"y": 3, "z": 4}}
    assert deep_merge(base, override) == {"a": {"x": 1, "y": 3, "z": 4}, "keep": True}
    assert base == {"a": {"x": 1, "y": 2}, "keep": True}  # 不改输入


def test_lists_replace_not_append():
    assert deep_merge({"plugins": ["a", "b"]}, {"plugins": ["c"]}) == {"plugins": ["c"]}


def test_scalars_replace():
    assert deep_merge({"execution": {"fps": 25}}, {"execution": {"fps": 30}}) == {"execution": {"fps": 30}}


def test_project_values_beat_preset(tmp_path):
    text = MINIMAL + "execution:\n  fps: 30\nplugins: [only-one]\n"
    eff = load_config(_write(tmp_path, text))
    assert eff.config.execution.fps == 30
    assert eff.config.plugins == ["only-one"]  # 列表整体替换，不追加预设


def test_runtime_overrides_beat_project(tmp_path):
    text = MINIMAL + "execution:\n  fps: 30\n"
    eff = load_config(_write(tmp_path, text), overrides={"execution": {"fps": 50}})
    assert eff.config.execution.fps == 50


def test_relative_paths_resolved_to_config_dir(tmp_path):
    base = tmp_path / "项目 甲"
    base.mkdir()
    text = MINIMAL + "sources:\n  - kind: novel\n    path: 素材/小说.txt\n"
    eff = load_config(_write(base, text))
    assert eff.base_dir == base.resolve()
    assert eff.snapshot["sources"][0]["path"] == str((base / "素材" / "小说.txt").resolve())
    assert eff.snapshot["storage"]["artifacts_dir"] == str((base / "artifacts").resolve())
    assert eff.snapshot["outputs"]["dir"] == str((base / "outputs").resolve())
    # 原始配置对象保留相对路径，快照才是生效值
    assert eff.config.sources[0].path == "素材/小说.txt"


def test_effective_snapshot_digest_stable(tmp_path):
    p = _write(tmp_path, MINIMAL)
    a, b = load_config(p), load_config(p)
    assert a.digest == b.digest and len(a.digest) == 64
    c = load_config(p, overrides={"execution": {"fps": 30}})
    assert c.digest != a.digest


def test_development_preset_only_mocks():
    dev = preset_defaults("development")
    assert dev["plugins"] == ["mock-llm", "mock-image", "mock-tts", "mock-typesetter", "mock-video"]
    assert dev["execution"]["preset"] == "development"
    local = preset_defaults("local")
    assert local["plugins"] == []
    assert local["execution"]["preset"] == "local"
    with pytest.raises(ConfigError):
        preset_defaults("cloud")


def test_plugin_options_free_form(tmp_path):
    text = MINIMAL + (
        "plugin_options:\n"
        "  ollama:\n"
        "    base_url: http://127.0.0.1:11434\n"
        "    model: qwen2.5:7b\n"
    )
    eff = load_config(_write(tmp_path, text))
    assert eff.config.plugin_options["ollama"]["model"] == "qwen2.5:7b"


def test_contradictory_constraint_rejected(tmp_path):
    text = MINIMAL + "execution:\n  max_attempts_per_object: 0\n"
    with pytest.raises(ConfigError) as ei:
        load_config(_write(tmp_path, text))
    assert "max_attempts_per_object" in str(ei.value)


def test_non_mapping_root_rejected(tmp_path):
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, "- a\n- b\n"))