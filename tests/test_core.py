"""稳定内核单测：状态机转移、能力路由（纯函数）、产物原子写入与版本树。"""
import hashlib
from pathlib import Path

import pytest

from inkreel.core.models import Manifest, StepState
from inkreel.core.registry import NoPluginError, PluginSpec, Registry, select
from inkreel.core.state import InvalidTransitionError, can_transition, transition
from inkreel.core.store import ArtifactStore, atomic_write, sha256_file
from inkreel.plugins.mock import MockImage


def test_state_machine_happy_path():
    assert can_transition(StepState.DRAFT, StepState.GENERATING)
    assert transition(StepState.DRAFT, StepState.GENERATING) == StepState.GENERATING
    assert transition(StepState.GENERATING, StepState.PREVIEW) == StepState.PREVIEW
    assert transition(StepState.PREVIEW, StepState.REVISING) == StepState.REVISING
    assert transition(StepState.REVISING, StepState.GENERATING) == StepState.GENERATING
    assert transition(StepState.PREVIEW, StepState.LOCKED) == StepState.LOCKED


def test_state_machine_rejects_invalid():
    assert not can_transition(StepState.LOCKED, StepState.DRAFT)
    with pytest.raises(InvalidTransitionError):
        transition(StepState.LOCKED, StepState.DRAFT)


def test_select_routes_by_capability_and_vram():
    specs = [
        PluginSpec("img-big", "image.anime", "1", 24, "FAIPL", MockImage),
        PluginSpec("img-small", "image.anime", "1", 8, "FAIPL", MockImage),
    ]
    assert select(specs, "image.anime", max_vram=8).id == "img-small"
    assert select(specs, "image.anime", max_vram=24).id == "img-small"


def test_select_excludes_license():
    specs = [
        PluginSpec("nc", "image.anime", "1", 8, "noncommercial", MockImage),
        PluginSpec("ok", "image.anime", "1", 8, "apache", MockImage),
    ]
    assert select(specs, "image.anime", exclude_license=["noncommercial"]).id == "ok"


def test_select_no_plugin_raises():
    with pytest.raises(NoPluginError):
        select([], "image.anime")


def test_registry_resolve_instantiates():
    reg = Registry()
    reg.register(PluginSpec("mock-image", "image.anime", "0.1", 0, "mock", MockImage))
    inst = reg.resolve("image.anime")
    assert inst.plugin_id == "mock-image"


def test_atomic_write_and_hash(tmp_path):
    p = tmp_path / "a.bin"
    h = atomic_write(p, b"hello")
    assert p.read_bytes() == b"hello"
    assert h == sha256_file(p)
    assert h == hashlib.sha256(b"hello").hexdigest()


def test_store_versioning_and_manifest(tmp_path):
    store = ArtifactStore(tmp_path)
    m = Manifest(plugin_id="mock-image", plugin_version="0.1", params={}, seed=1, upstream_hashes=[])
    a1 = store.save("panel", b"v1", m)
    a2 = store.save("panel", b"v2", m)
    assert a1.sha256 != a2.sha256
    assert Path(a1.path).exists() and Path(a2.path).exists()
    assert a1.manifest.plugin_id == "mock-image"
    again = store.save("panel", b"v1", m)
    assert again.sha256 == a1.sha256
