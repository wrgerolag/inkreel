from __future__ import annotations

import json
import subprocess
from urllib.error import URLError
from urllib.request import Request, urlopen


class BackendUnavailableError(RuntimeError):
    pass


def post(url: str, payload: dict) -> bytes:
    req = Request(url, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=180) as response:
            return response.read()
    except (URLError, TimeoutError) as e:
        raise BackendUnavailableError(f"本地后端请求失败：{url}") from e


def post_json(url: str, payload: dict) -> dict:
    return json.loads(post(url, payload))


def get_bytes(url: str) -> bytes:
    try:
        with urlopen(url, timeout=180) as response:
            return response.read()
    except (URLError, TimeoutError) as e:
        raise BackendUnavailableError(f"本地后端请求失败：{url}") from e


def run_command(args: list[str]) -> bytes:
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=300).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise BackendUnavailableError(f"本地引擎执行失败：{args[0]}") from e
