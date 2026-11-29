"""产物存储：原子写入 + sha256 内容寻址 + 版本树（v2.1 §13.16）。"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from .models import Artifact, Manifest


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: str | Path, data: bytes) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return hashlib.sha256(data).hexdigest()


class ArtifactStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, kind: str, data: bytes, manifest: Manifest) -> Artifact:
        digest = hashlib.sha256(data).hexdigest()
        aid = f"{kind}-{digest[:12]}"
        path = self.root / kind / f"{aid}.bin"
        atomic_write(path, data)
        return Artifact(id=aid, kind=kind, path=str(path), sha256=digest, manifest=manifest)

    def path_for(self, aid: str) -> Path:
        kind = aid.split("-", 1)[0]
        return self.root / kind / f"{aid}.bin"

    def read(self, aid: str) -> bytes:
        return self.path_for(aid).read_bytes()
