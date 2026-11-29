"""七类引擎契约（ABC）。任何插件实现契约并通过契约测试即可注册替换。

内核只依赖此处的抽象接口，不依赖具体模型/引擎——这是抗迭代的关键边界。
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class Adapter(ABC):
    capability: str = ""
    plugin_id: str = ""
    plugin_version: str = "0.0"
    vram_gb: float = 0.0
    license: str = "unknown"
    features: tuple[str, ...] = ()
    dev_only: bool = False

    def manifest(self) -> dict:
        return {
            "plugin_id": self.plugin_id,
            "plugin_version": self.plugin_version,
            "capability": self.capability,
            "vram_gb": self.vram_gb,
            "license": self.license,
            "features": list(self.features),
            "dev_only": self.dev_only,
        }


class LLMAdapter(Adapter):
    capability = "llm"

    @abstractmethod
    def complete(self, prompt: str, schema: dict | None = None) -> str: ...


class ImageAdapter(Adapter):
    capability = "image.anime"

    @abstractmethod
    def generate(
        self, prompt: str, size: tuple[int, int], seed: int, ref: str | None = None
    ) -> bytes: ...


class VideoAdapter(Adapter):
    capability = "video"

    @abstractmethod
    def animate(self, keyframe: bytes, duration: float, motion: str) -> bytes: ...

    def concat(self, clips: list[bytes], transitions: list[dict] | None = None) -> bytes:
        """拼接多个视频片段为合成片段；默认实现为简单字节拼接，真引擎覆盖。"""
        return b"".join(clips)


class TTSAdapter(Adapter):
    capability = "tts"

    @abstractmethod
    def synthesize(self, text: str, voice: str) -> bytes: ...

    @abstractmethod
    def dry_run_duration(self, text: str, voice: str) -> float: ...


class TypesetterAdapter(Adapter):
    capability = "typeset"

    @abstractmethod
    def layout(self, panel: bytes, dialogue: list[str]) -> bytes: ...

    def compose_page(
        self,
        panels: list[bytes],
        dialogues: list[list[str]],
        canvas_size: tuple[int, int] = (1080, 1536),
        reading_direction: str = "ltr",
        grid: tuple[int, int] = (2, 2),
    ) -> bytes:
        """将多个分格+对白组合为排版页面；默认实现为 JSON 结构化描述，真引擎覆盖。"""
        import json as _json
        cols, rows = grid
        pw = canvas_size[0] // cols
        ph = canvas_size[1] // rows
        placements = []
        for i, (panel, dlgs) in enumerate(zip(panels, dialogues)):
            r, c = divmod(i, cols)
            if reading_direction == "rtl":
                c = cols - 1 - c
            placements.append({
                "index": i, "x": c * pw, "y": r * ph, "w": pw, "h": ph,
                "panel_size": len(panel),
                "dialogue": dlgs,
            })
        return _json.dumps({
            "canvas": list(canvas_size), "grid": list(grid),
            "reading_direction": reading_direction, "placements": placements,
        }, ensure_ascii=False).encode("utf-8")

    def export_pdf(self, pages: list[bytes], metadata: dict | None = None) -> bytes:
        """将排版页面合成为 PDF 导出；默认实现为 JSON 归档包，真引擎覆盖。"""
        import json as _json
        archive = {
            "format": "mock-pdf-archive",
            "page_count": len(pages),
            "metadata": metadata or {},
            "pages": [{"index": i, "size": len(p)} for i, p in enumerate(pages)],
        }
        header = _json.dumps(archive, ensure_ascii=False).encode("utf-8")
        body = b"".join(pages)
        return header + b"\n---PAGES---\n" + body


class VLMAdapter(Adapter):
    capability = "vlm"

    @abstractmethod
    def caption(self, image: bytes) -> str: ...


class DepthAdapter(Adapter):
    capability = "depth"

    @abstractmethod
    def estimate(self, image: bytes) -> bytes: ...
