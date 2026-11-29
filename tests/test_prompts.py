"""提示词模板外置 + 加载器单测（M2.1）。

模板用 string.Template 的 ${var} 占位（与 JSON 花括号不冲突）；
核心约束④：模板不含任何安全审核/内容过滤指令。
"""
from pathlib import Path

import pytest

from inkreel.core.prompts import (
    DEFAULT_PROMPTS_DIR,
    load_template,
    render,
    render_named,
)


def test_render_substitutes_variables():
    assert render("你好 ${name}，雪夜", name="阿灯") == "你好 阿灯，雪夜"


def test_render_preserves_json_braces():
    tpl = '输出 JSON：{"id": "${id}", "characters": ["${who}"]}'
    assert render(tpl, id="sh1", who="阿灯") == '输出 JSON：{"id": "sh1", "characters": ["阿灯"]}'


def test_render_missing_variable_raises():
    with pytest.raises(KeyError):
        render("缺 ${missing}")


def test_load_template_from_dir(tmp_path):
    (tmp_path / "greet.txt").write_text("模板 ${x}", encoding="utf-8")
    assert load_template("greet", tmp_path) == "模板 ${x}"
    assert render_named("greet", tmp_path, x="值") == "模板 值"


def test_load_missing_template_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_template("不存在", tmp_path)


@pytest.mark.parametrize("name", ["story_analysis", "script", "storyboard", "revision_plan"])
def test_default_templates_exist_and_render(name):
    tpl = load_template(name)
    assert tpl.strip(), f"{name} 模板为空"
    # 核心约束④：不得含安全审核/内容过滤指令
    for banned in ("安全审核", "内容过滤", "敏感词", "safety checker"):
        assert banned not in tpl, f"{name} 含审查指令 {banned}"


def test_default_prompts_dir_is_project_root():
    assert DEFAULT_PROMPTS_DIR.name == "prompts"
    assert DEFAULT_PROMPTS_DIR.is_dir()