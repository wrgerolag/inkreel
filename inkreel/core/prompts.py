"""提示词模板外置加载器（M2.1）。

模板存于项目根 prompts/，用 string.Template 的 ${var} 占位渲染——
与提示词内 JSON 示例的花括号互不冲突。工作流即配置：改提示词不动代码。
核心约束④：模板不含任何安全审核/内容过滤指令。
"""
from __future__ import annotations

from pathlib import Path
from string import Template

DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


def load_template(name: str, prompts_dir: Path | str | None = None) -> str:
    directory = Path(prompts_dir) if prompts_dir is not None else DEFAULT_PROMPTS_DIR
    path = directory / f"{name}.txt"
    if not path.is_file():
        raise FileNotFoundError(f"提示词模板不存在：{path}")
    return path.read_text(encoding="utf-8")


def render(template: str, **variables: str) -> str:
    """纯函数渲染；缺占位变量抛 KeyError（确定性失败，不静默吞）。"""
    return Template(template).substitute(**variables)


def render_named(name: str, prompts_dir: Path | str | None = None, **variables: str) -> str:
    return render(load_template(name, prompts_dir), **variables)