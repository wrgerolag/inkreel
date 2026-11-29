"""共享夹具：构建仅含 mock 插件的注册表（无硬件/无模型依赖）。"""
import pytest

from inkreel.core.registry import Registry
from inkreel.core.store import ArtifactStore
from inkreel.plugins.mock import register_all


@pytest.fixture
def registry():
    reg = Registry()
    register_all(reg)
    return reg


@pytest.fixture
def store(tmp_path):
    return ArtifactStore(tmp_path / "artifacts")
