"""Run against a matching host checkout with isolated persistence and data paths."""

import os
import sys
from pathlib import Path

import pytest

project = Path(__file__).resolve().parents[1]
# 工作流已通过 PYTHONPATH 提供匹配的宿主，直接测试安装后的插件。
if os.environ.get("GITHUB_ACTIONS") != "true":
    source_setting = os.environ.get("AUTO_MAS_HOST_SOURCE")
    source = (
        Path(source_setting).resolve()
        if source_setting
        else next(
            (parent for parent in project.parents if (parent / "app/config").is_dir()),
            None,
        )
    )
    if source is None or not (source / "app/config").is_dir():
        raise pytest.UsageError(
            "Set AUTO_MAS_HOST_SOURCE to the AUTO-MAS host checkout."
        )

    adapter = Path(os.environ.get("AUTO_MAS_ADAPTER_SITE", project / "src")).resolve()
    sys.path[:0] = [
        str(project),
        str(adapter),
        str(source),
        str(source / "plugins/auto_mas_core/src"),
    ]


@pytest.fixture(autouse=True)
def isolated_host(tmp_path_factory, monkeypatch):
    from app.config import config_manager
    from app.core import Config

    roots = dict(config_manager._roots)
    config_manager._roots.clear()
    workspace = tmp_path_factory.mktemp("oknte-host")
    monkeypatch.chdir(workspace)
    for name, directory in {
        "work_path": ".",
        "install_path": ".",
        "data_path": "data",
        "config_path": "config",
        "debug_path": "debug",
        "history_path": "history",
        "script_path": "script",
        "temp_path": "temp",
        "plugins_path": "plugins",
    }.items():
        target = workspace / directory
        target.mkdir(exist_ok=True)
        monkeypatch.setattr(Config, name, target)
    yield Config
    handle = config_manager._save_handle
    if handle is not None and not handle.done() and not handle.get_loop().is_closed():
        handle.cancel()
    config_manager._save_handle = None
    config_manager._roots.clear()
    config_manager._roots.update(roots)
