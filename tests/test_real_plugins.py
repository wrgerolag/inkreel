"""真引擎插件骨架测试（候选 1）。

策略：把易错的请求/命令/工作流构造抽成纯函数单测；活方法用注入的假 transport 测，
不依赖任何真实后端/硬件（用户已明确「现在只做代码实现，后续测试后续再说」）。
后端缺失时抛 BackendUnavailableError，而非裸 urllib/subprocess 异常。
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from inkreel.plugins._transport import BackendUnavailableError
from inkreel.plugins.comfyui import ComfyUIImage, build_workflow, load_workflow
from inkreel.plugins.ffmpeg import FFmpegVideo, build_zoompan_args
from inkreel.plugins.gpt_sovits import GPTSoVITSTTS, build_tts_payload, wav_duration
from inkreel.plugins.ollama import OllamaLLM, build_chat_payload, parse_chat_response
from inkreel.plugins.sdcpp import SdCppImage, build_sd_args

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MP4_MAGIC = b"\x00\x00\x00\x18ftypmp42"


def _wav(seconds: float, rate: int = 16000, channels: int = 1, bits: int = 16) -> bytes:
    """构造最小 PCM WAV，用于确定性验证 wav_duration。"""
    byte_rate = rate * channels * bits // 8
    data_size = int(seconds * byte_rate)
    fmt = struct.pack("<HHIIHH", 1, channels, rate, byte_rate, channels * bits // 8, bits)
    return (
        b"RIFF"
        + struct.pack("<I", 36 + data_size)
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", data_size)
        + b"\x00" * data_size
    )


# ---------- ollama：纯构造 + 解析 ----------

def test_build_chat_payload_plain():
    p = build_chat_payload("qwen2.5:7b", "写剧本")
    assert p["model"] == "qwen2.5:7b"
    assert p["messages"] == [{"role": "user", "content": "写剧本"}]
    assert p["stream"] is False
    assert "format" not in p


def test_build_chat_payload_json_schema():
    p = build_chat_payload("m", "分镜", schema={"kind": "shots"})
    assert p["format"] == "json"


def test_parse_chat_response():
    assert parse_chat_response({"message": {"content": "结果"}}) == "结果"


def test_ollama_complete_wires_transport():
    seen = []

    def fake(url, payload):
        seen.append((url, payload))
        return {"message": {"content": "结果文本"}}

    llm = OllamaLLM(model="m", base_url="http://x", transport=fake)
    assert llm.complete("提示", schema={"kind": "shots"}) == "结果文本"
    assert seen[0][0] == "http://x/api/chat"
    assert seen[0][1]["model"] == "m"
    assert seen[0][1]["format"] == "json"


def test_ollama_propagates_backend_unavailable():
    def fake(url, payload):
        raise BackendUnavailableError("后端未启动")

    with pytest.raises(BackendUnavailableError):
        OllamaLLM(transport=fake).complete("x")


# ---------- comfyui：工作流占位替换（纯函数，不可变） ----------

def test_build_workflow_substitutes_and_types():
    tpl = {"text": "${prompt}", "seed": "${seed}", "width": "${width}", "height": "${height}"}
    out = build_workflow(tpl, "雪夜", 7, 768, 1024)
    assert out == {"text": "雪夜", "seed": 7, "width": 768, "height": 1024}


def test_build_workflow_nested_and_no_mutation():
    tpl = {"nodes": [{"inputs": {"text": "画${prompt}"}}], "seed": "${seed}"}
    out = build_workflow(tpl, "灯", 3, 64, 64)
    assert out["nodes"][0]["inputs"]["text"] == "画灯"
    assert out["seed"] == 3
    # 原模板未被修改
    assert tpl["nodes"][0]["inputs"]["text"] == "画${prompt}"
    assert tpl["seed"] == "${seed}"


def test_build_workflow_missing_placeholder_raises():
    with pytest.raises(KeyError):
        build_workflow({"text": "${unknown}"}, "p", 1, 64, 64)


def test_load_workflow_reads_json(tmp_path):
    wf = tmp_path / "wf.json"
    wf.write_text(json.dumps({"text": "${prompt}"}), encoding="utf-8")
    assert load_workflow(wf) == {"text": "${prompt}"}


def test_comfyui_generate_wires_transport(tmp_path):
    wf = tmp_path / "wf.json"
    wf.write_text(json.dumps({"text": "${prompt}", "seed": "${seed}"}), encoding="utf-8")
    seen = []

    def fake(url, workflow):
        seen.append((url, workflow))
        return PNG_MAGIC

    img = ComfyUIImage(workflow_path=wf, base_url="http://c", transport=fake)
    assert img.generate("雪夜", (768, 1024), seed=7) == PNG_MAGIC
    assert seen[0][0] == "http://c"
    assert seen[0][1]["text"] == "雪夜"
    assert seen[0][1]["seed"] == 7


def test_comfyui_default_workflow_exists():
    # 默认工作流随包提供，模型名外置在 JSON 而非代码
    img = ComfyUIImage()
    assert Path(img.workflow_path).is_file()
    tpl = load_workflow(img.workflow_path)
    assert "${prompt}" in json.dumps(tpl, ensure_ascii=False)


# ---------- sdcpp：命令构造（纯函数）+ 文件读写活方法 ----------

def test_build_sd_args():
    args = build_sd_args("雪夜", (768, 1024), 7, "model.safetensors", "out.png")
    assert args == [
        "sd", "-m", "model.safetensors", "-p", "雪夜",
        "-W", "768", "-H", "1024", "--seed", "7", "-o", "out.png",
    ]


def test_sdcpp_generate_runs_and_reads_output():
    seen = []

    def fake(args):
        seen.append(args)
        out = args[args.index("-o") + 1]
        Path(out).write_bytes(PNG_MAGIC)
        return b""

    img = SdCppImage(model_path="m.safetensors", transport=fake)
    assert img.generate("雪夜", (64, 64), seed=3) == PNG_MAGIC
    assert "-m" in seen[0] and "m.safetensors" in seen[0]
    assert "--seed" in seen[0] and "3" in seen[0]


# ---------- ffmpeg：zoompan 命令构造（纯函数）+ 活方法 ----------

def test_build_zoompan_args():
    args = build_zoompan_args("in.png", 5.0, "zoompan", "out.mp4")
    assert args[0] == "ffmpeg"
    assert args[args.index("-i") + 1] == "in.png"
    assert "-vf" in args and "zoompan" in args[args.index("-vf") + 1]
    assert args[args.index("-t") + 1] == "5.0"
    assert args[-1] == "out.mp4"


def test_build_zoompan_unknown_motion_rejected():
    with pytest.raises(ValueError):
        build_zoompan_args("in.png", 3.0, "nonexistent", "out.mp4")


def test_ffmpeg_animate_writes_keyframe_and_reads_clip():
    seen = []

    def fake(args):
        seen.append(args)
        inp = args[args.index("-i") + 1]
        assert Path(inp).read_bytes() == PNG_MAGIC  # 关键帧已落临时文件
        Path(args[-1]).write_bytes(MP4_MAGIC)
        return b""

    vid = FFmpegVideo(transport=fake)
    assert vid.animate(PNG_MAGIC, 5.0, "zoompan").startswith(MP4_MAGIC)
    assert "-t" in seen[0]


# ---------- gpt_sovits：请求构造 + WAV 时长解析（纯函数） ----------

def test_build_tts_payload():
    p = build_tts_payload("你好", "v")
    assert p["text"] == "你好"
    assert p["voice"] == "v"


def test_wav_duration_parses_pcm():
    assert wav_duration(_wav(2.5)) == pytest.approx(2.5)
    assert wav_duration(_wav(1.0, rate=24000, channels=2)) == pytest.approx(1.0)


def test_wav_duration_rejects_non_wav():
    with pytest.raises(ValueError):
        wav_duration(b"not a wav file")


def test_gpt_sovits_synthesize_and_dry_run():
    wav = _wav(2.0)
    seen = []

    def fake(url, payload):
        seen.append((url, payload))
        return wav

    tts = GPTSoVITSTTS(base_url="http://g", transport=fake)
    assert tts.synthesize("你好", "v") == wav
    assert tts.dry_run_duration("你好", "v") == pytest.approx(2.0)
    assert seen[0][0] == "http://g/tts"
    assert seen[0][1]["text"] == "你好"