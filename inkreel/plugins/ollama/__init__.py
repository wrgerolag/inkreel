from __future__ import annotations

from inkreel.adapters.base import LLMAdapter
from inkreel.plugins._transport import post_json


def build_chat_payload(model: str, prompt: str, schema: dict | None = None) -> dict:
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False}
    if schema is not None:
        payload["format"] = "json"
    return payload


def parse_chat_response(response: dict) -> str:
    return response["message"]["content"]


class OllamaLLM(LLMAdapter):
    plugin_id = "ollama-llm"
    plugin_version = "0.1"
    vram_gb = 6.0
    license = "model-dependent"

    def __init__(self, model="qwen2.5:7b", base_url="http://127.0.0.1:11434", transport=None):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.transport = transport or post_json

    def complete(self, prompt: str, schema: dict | None = None) -> str:
        return parse_chat_response(self.transport(
            self.base_url + "/api/chat", build_chat_payload(self.model, prompt, schema)
        ))
