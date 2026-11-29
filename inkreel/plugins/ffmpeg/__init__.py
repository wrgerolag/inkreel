from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory

from inkreel.adapters.base import VideoAdapter
from inkreel.plugins._transport import run_command


def build_zoompan_args(input_path, duration, motion, output_path, binary="ffmpeg") -> list[str]:
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("片段时长须为正数")
    if motion != "zoompan":
        raise ValueError(f"不支持的运镜：{motion}")
    frames = math.ceil(duration * 25)
    vf = f"zoompan=z='min(zoom+0.0015,1.5)':d={frames}:s=1920x1080:fps=25"
    return [binary, "-y", "-i", str(input_path), "-vf", vf, "-t", str(duration),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output_path)]


class FFmpegVideo(VideoAdapter):
    plugin_id = "ffmpeg-video"
    plugin_version = "0.1"
    license = "GPL/LGPL"

    def __init__(self, binary="ffmpeg", transport=None):
        self.binary = binary
        self.transport = transport or run_command

    def animate(self, keyframe: bytes, duration: float, motion: str) -> bytes:
        with TemporaryDirectory(prefix="inkreel-video-") as directory:
            source = Path(directory) / "keyframe.png"
            output = Path(directory) / "clip.mp4"
            source.write_bytes(keyframe)
            self.transport(build_zoompan_args(source, duration, motion, output, self.binary))
            return output.read_bytes()
