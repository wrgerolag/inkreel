from __future__ import annotations

import json
import time
from pathlib import Path
from string import Template
from urllib.parse import urlencode

from inkreel.adapters.base import ImageAdapter
from inkreel.plugins._transport import BackendUnavailableError, get_bytes, post_json

DEFAULT_WORKFLOW = Path(__file__).resolve().parents[3] / "workflows" / "anime_txt2img.json"


def load_workflow(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_workflow(template: dict, prompt: str, seed: int, width: int, height: int, ref=None) -> dict:
    values = {"prompt": prompt, "seed": seed, "width": width, "height": height, "ref": ref or ""}

    def replace(value):
        if isinstance(value, dict):
            return {k: replace(v) for k, v in value.items()}
        if isinstance(value, list):
            return [replace(v) for v in value]
        if isinstance(value, str):
            for key, replacement in values.items():
                if value == "${" + key + "}":
                    return replacement
            return Template(value).substitute(values)
        return value

    return replace(template)


def execute_workflow(base_url: str, workflow: dict) -> bytes:
    submitted = post_json(base_url + "/prompt", {"prompt": workflow})
    prompt_id = submitted["prompt_id"]
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        history = json.loads(get_bytes(base_url + "/history/" + prompt_id))
        result = history.get(prompt_id)
        if result:
            if result.get("status", {}).get("status_str") == "error":
                raise BackendUnavailableError("图像工作流执行失败")
            for output in result.get("outputs", {}).values():
                if output.get("images"):
                    image = output["images"][0]
                    return get_bytes(base_url + "/view?" + urlencode(image))
        time.sleep(0.2)
    raise BackendUnavailableError("图像工作流等待超时")


class ComfyUIImage(ImageAdapter):
    plugin_id = "comfyui-image"
    plugin_version = "0.1"
    vram_gb = 8.0
    license = "model-dependent"
    features = ("seed",)

    def __init__(self, workflow_path=None, base_url="http://127.0.0.1:8188", transport=None):
        self.workflow_path = Path(workflow_path) if workflow_path else DEFAULT_WORKFLOW
        self.base_url = base_url.rstrip("/")
        self.transport = transport or execute_workflow

    def generate(self, prompt, size, seed, ref=None) -> bytes:
        template = load_workflow(self.workflow_path)
        if ref and "${ref}" not in json.dumps(template):
            raise NotImplementedError("当前工作流未配置角色参考图节点")
        return self.transport(self.base_url, build_workflow(template, prompt, seed, *size, ref=ref))
