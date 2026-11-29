"""mock 插件：无硬件/无模型依赖，供内核与 UI 开发、契约测试、端到端冒烟。

真引擎（ollama/comfyui/sdcpp/ffmpeg/gpt_sovits）日后作为同级插件插入，内核零改动。
"""
from __future__ import annotations

import base64
import json

from inkreel.adapters.base import (
    ImageAdapter,
    LLMAdapter,
    TTSAdapter,
    TypesetterAdapter,
    VideoAdapter,
)
from inkreel.core.registry import Registry

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class MockLLM(LLMAdapter):
    plugin_id = "mock-llm"
    plugin_version = "0.1"
    license = "mock"
    dev_only = True

    def complete(self, prompt: str, schema: dict | None = None) -> str:
        if schema and schema.get("kind") == "plan":
            return json.dumps(
                {"summary": prompt, "changes": ["调整生成参数", "重抽受影响项"], "regenerate": True},
                ensure_ascii=False,
            )
        if schema and schema.get("kind") == "analysis":
            return json.dumps(
                {
                    "events": [
                        {
                            "chapter_id": "ch1",
                            "summary": "少年阿灯雪夜捡到一盏会呼吸的纸灯",
                            "characters": ["阿灯"],
                            "thread": "主线·羁绊",
                            "emotion": "好奇",
                            "est_duration": 40,
                        },
                        {
                            "chapter_id": "ch2",
                            "summary": "守灯人讲述灯灭之夜的往事",
                            "characters": ["阿灯", "守灯人"],
                            "thread": "主线·悬念",
                            "emotion": "压抑",
                            "est_duration": 55,
                        },
                    ],
                    "character_book": [
                        {"name": "阿灯", "appearance": "少年，缩着脖子", "relations": "主角", "notes": "提灯独行，决意送灯回钟楼"},
                        {"name": "守灯人", "appearance": "前朝守灯人，自灯影浮现", "relations": "阿灯的引路人", "notes": "灯灭之夜的见证者"},
                    ],
                    "carry_summary": "阿灯捡到纸灯，遇见守灯人。",
                },
                ensure_ascii=False,
            )
        if schema and schema.get("kind") == "shots":
            return json.dumps(
                [
                    {
                        "id": "sh1",
                        "scene_id": "sc1",
                        "description": "雪巷远景，少年阿灯提灯独行",
                        "dialogue": ["这灯……还亮着。"],
                        "emotion": "calm",
                        "camera": "wide",
                        "duration": 0,
                        "characters": ["阿灯"],
                    },
                    {
                        "id": "sh2",
                        "scene_id": "sc1",
                        "description": "特写：纸灯在掌心亮起",
                        "dialogue": [],
                        "emotion": "wonder",
                        "camera": "closeup",
                        "duration": 0,
                        "characters": ["阿灯"],
                    },
                    {
                        "id": "sh3",
                        "scene_id": "sc2",
                        "description": "守灯人自灯影中浮现",
                        "dialogue": ["你终于来了。"],
                        "emotion": "tense",
                        "camera": "medium",
                        "duration": 0,
                        "characters": ["阿灯", "守灯人"],
                    },
                ],
                ensure_ascii=False,
            )
        if schema and schema.get("kind") == "assets":
            return json.dumps(
                [
                    {
                        "asset_id": "asset-alight",
                        "revision": 1,
                        "kind": "character",
                        "name": "阿灯",
                        "reference_images": [],
                        "style": "水墨少年，缩着脖子，提灯",
                        "outfit_state": "旧棉袄，灯笼微光",
                    },
                    {
                        "asset_id": "asset-keeper",
                        "revision": 1,
                        "kind": "character",
                        "name": "守灯人",
                        "reference_images": [],
                        "style": "前朝守灯人，自灯影浮现",
                        "outfit_state": "半透明，灯影摇曳",
                    },
                ],
                ensure_ascii=False,
            )
        return "mock剧本：雪夜，少年阿灯提灯独行，遇见守灯人。"


class MockImage(ImageAdapter):
    plugin_id = "mock-image"
    plugin_version = "0.1"
    license = "mock"
    dev_only = True
    features = ("seed",)

    def generate(
        self, prompt: str, size: tuple[int, int], seed: int, ref: str | None = None
    ) -> bytes:
        return _PNG_1X1 + bytes([seed % 256])


class MockTTS(TTSAdapter):
    plugin_id = "mock-tts"
    plugin_version = "0.1"
    license = "mock"
    dev_only = True

    def dry_run_duration(self, text: str, voice: str) -> float:
        return round(len(text) * 0.12 + 0.5, 3)

    def synthesize(self, text: str, voice: str) -> bytes:
        return b"RIFF\x00\x00\x00\x00WAVEfmt "


class MockTypesetter(TypesetterAdapter):
    plugin_id = "mock-typesetter"
    plugin_version = "0.1"
    license = "mock"
    dev_only = True

    def layout(self, panel: bytes, dialogue: list[str]) -> bytes:
        return panel + b"|typeset:" + "|".join(dialogue).encode("utf-8")


class MockVideo(VideoAdapter):
    plugin_id = "mock-video"
    plugin_version = "0.1"
    license = "mock"
    dev_only = True

    def animate(self, keyframe: bytes, duration: float, motion: str) -> bytes:
        return b"\x00\x00\x00\x18ftypmp42" + keyframe


def register_all(reg: Registry) -> None:
    from inkreel.plugins.catalog import register_mock_plugins

    register_mock_plugins(reg)
