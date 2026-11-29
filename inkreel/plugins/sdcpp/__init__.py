from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from inkreel.adapters.base import ImageAdapter
from inkreel.plugins._transport import BackendUnavailableError, run_command


def build_sd_args(prompt, size, seed, model_path, output_path, binary="sd") -> list[str]:
    return [binary, "-m", str(model_path), "-p", prompt, "-W", str(size[0]),
            "-H", str(size[1]), "--seed", str(seed), "-o", str(output_path)]


class SdCppImage(ImageAdapter):
    plugin_id = "sdcpp-image"
    plugin_version = "0.1"
    vram_gb = 4.0
    license = "model-dependent"
    features = ("seed",)

    def __init__(self, model_path="", binary="sd", transport=None):
        self.model_path = model_path
        self.binary = binary
        self.transport = transport or run_command

    def generate(self, prompt, size, seed, ref=None) -> bytes:
        if not self.model_path:
            raise BackendUnavailableError("尚未配置图像模型路径")
        if ref:
            raise NotImplementedError("当前图像插件尚未实现角色参考图条件输入")
        with TemporaryDirectory(prefix="inkreel-image-") as directory:
            output = Path(directory) / "out.png"
            self.transport(build_sd_args(prompt, size, seed, self.model_path, output, self.binary))
            return output.read_bytes()
