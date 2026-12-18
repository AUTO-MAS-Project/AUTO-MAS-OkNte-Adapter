import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.utils.common.process import manager as process_manager

from auto_mas_oknte_adapter.config import OkNteConfig
from auto_mas_oknte_adapter.tools import runtime
from auto_mas_oknte_adapter.tools.runtime import (
    OkNteProcessManager,
    runtime_executables,
)

pytestmark = pytest.mark.asyncio

_DOWNLOAD = "Downloading onnxocr_ppocrv6-0.0.1-py3-none-any.whl (32.7 MB)"
_UPDATE_FAILURE = (
    "Update to version v1.5.10 failed: Command failed (python.exe -m pip install "
    "-r requirements.txt): exit code: 2"
)
_UPDATE_RECORD_FAILED = "Failed to record update progress: access denied"
_UPDATE_SAVE_FAILED = (
    "Update completed, but its state could not be saved: access denied"
)
_FAILED_UPDATE = {
    8: _DOWNLOAD,
    75: ("ERROR", "WARNING: Retrying after ReadTimeoutError"),
    85: ("ERROR", "pip._vendor.urllib3.exceptions.ReadTimeoutError: Read timed out."),
    89: "Rollback complete. The app is back on version v1.5.8.",
    90: ("ERROR", _UPDATE_FAILURE),
}


@pytest.mark.parametrize(
    ("progress", "runtime_at", "cancel_at", "expected_end", "tracking"),
    [
        pytest.param({8: _DOWNLOAD}, 400, None, 400, "auto", id="silent-download"),
        pytest.param({8: _DOWNLOAD}, 400, None, 400, "custom", id="custom-target"),
        pytest.param({8: _DOWNLOAD}, 400, None, 400, "gui", id="gui-target"),
        pytest.param(
            {2: "Fetching updates for existing repository...", 3: "Fetch complete."},
            None,
            None,
            60,
            "auto",
            id="routine-update-check",
        ),
        pytest.param({}, None, None, 60, "auto", id="ignores-previous-launch"),
        pytest.param({8: _DOWNLOAD}, None, None, 60, "standalone", id="standalone"),
        pytest.param(
            {8: _DOWNLOAD, 250: _DOWNLOAD}, None, None, 908, "auto", id="stale-repeat"
        ),
        pytest.param(
            dict.fromkeys(range(10, 330, 30), _DOWNLOAD),
            None,
            None,
            340,
            "auto",
            id="continuous-repeat",
        ),
        pytest.param(
            {second: f"Downloading package-{second}.whl" for second in (8, 800, 1600)},
            None,
            None,
            1800,
            "auto",
            id="total-limit",
        ),
        pytest.param({8: _DOWNLOAD}, None, 100, 100, "auto", id="cancel"),
        pytest.param(_FAILED_UPDATE, None, None, 90, "auto", id="update-failed"),
        pytest.param(
            {2: ("APP_SERVICE", "v1.5.10"), 3: ("ERROR", _UPDATE_RECORD_FAILED)},
            None,
            None,
            3,
            "auto",
            id="update-progress-cannot-be-recorded",
        ),
        pytest.param(
            {8: _DOWNLOAD, 90: ("ERROR", _UPDATE_SAVE_FAILED)},
            None,
            None,
            90,
            "auto",
            id="update-result-cannot-be-saved",
        ),
    ],
)
async def test_launcher_startup(
    tmp_path, monkeypatch, progress, runtime_at, cancel_at, expected_end, tracking
):
    custom_name = "custom-runtime.exe"
    program = tmp_path / "ok-nte.exe"
    program.touch()
    if tracking == "standalone":
        (tmp_path / "_internal").mkdir()

    manager = OkNteProcessManager(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Script={
                "IfTrackProcess": True,
                "TrackProcessName": custom_name
                if tracking in {"custom", "gui"}
                else "",
            },
        )
    )
    logs = tmp_path / "logs"
    logs.mkdir()
    log = logs / "app.2026-11-24"
    app_id = "ok-nte"
    emitter = "pyappify_lib::emitter:"
    log.write_text(f"{emitter} INFO [{app_id}]: {_DOWNLOAD}\n", encoding="utf-8")

    elapsed = 0
    fields = {
        "name": custom_name if tracking == "custom" else "ok-nte.exe",
        "exe": str(runtime_executables(tmp_path)[0]),
        "cmdline": ["ok-nte.exe"],
        "create_time": 1000 + (runtime_at or 0),
    }
    body = SimpleNamespace(
        pid=os.getpid(), as_dict=lambda *, attrs: {attr: fields[attr] for attr in attrs}
    )
    clock = SimpleNamespace(monotonic=lambda: elapsed, time=lambda: 1000 + elapsed)
    monkeypatch.setattr(runtime, "time", clock)
    monkeypatch.setattr("app.task.pyappify_startup.time", clock)
    monkeypatch.setattr(process_manager, "time", clock)

    def running_processes():
        return [body] if runtime_at is not None and elapsed >= runtime_at else []

    monkeypatch.setattr(process_manager.psutil, "process_iter", running_processes)

    async def launch(*args, **kwargs):
        pass

    real_sleep = asyncio.sleep

    async def tick(delay):
        nonlocal elapsed
        if asyncio.current_task() is task:
            elapsed += 1
            if elapsed in progress:
                with log.open("a", encoding="utf-8") as stream:
                    entry = progress[elapsed]
                    level, message = (
                        entry if isinstance(entry, tuple) else ("INFO", entry)
                    )
                    if level == "APP_SERVICE":
                        stream.write(
                            f"pyappify_lib::app_service: Updating {app_id} to version {message}\n"
                        )
                    else:
                        stream.write(f"{emitter} {level} [{app_id}]: {message}\n")
        await real_sleep(0)

    async def run_in_thread(func, *args):
        return func(*args)

    monkeypatch.setattr(manager, "open_process", launch)
    monkeypatch.setattr(asyncio, "sleep", tick)
    monkeypatch.setattr(asyncio, "to_thread", run_in_thread)

    existing_tasks = asyncio.all_tasks()

    task = asyncio.create_task(
        manager.open_oknte(program, use_custom_target=tracking != "gui")
    )
    if cancel_at is not None:
        while not task.done() and elapsed < cancel_at:
            await real_sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    elif runtime_at is None:
        with pytest.raises(RuntimeError) as error:
            await task
        terminal_line = progress.get(expected_end)
        if terminal_line == ("ERROR", _UPDATE_FAILURE):
            assert f"{app_id.upper()} 启动器更新至 v1.5.10 失败" in str(error.value)
            assert "下载依赖时读取超时" in str(error.value)
        elif terminal_line == ("ERROR", _UPDATE_RECORD_FAILED):
            assert "v1.5.10" in str(error.value)
            assert "无法记录升级进度" in str(error.value)
        elif terminal_line == ("ERROR", _UPDATE_SAVE_FAILED):
            assert "无法保存升级结果" in str(error.value)
        assert manager.target_process is None
    else:
        await task
        assert manager.target_process is body
    assert expected_end <= elapsed <= expected_end + 1
    assert not (asyncio.all_tasks() - existing_tasks)


def _create_dir_link(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        os.symlink(target, link, target_is_directory=True)


async def test_runtime_process_tracking_and_cleanup_resolve_dir_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """安装根目录或 data 目录为符号链接/Junction 时，追踪、默认目标判定与清理均应命中真实路径。"""

    # 模拟 Scoop 两层目录链接：current -> 1.0.0，1.0.0/data -> persist/data
    version_dir = tmp_path / "apps" / "ok-nte" / "1.0.0"
    persist_data = tmp_path / "persist" / "ok-nte" / "data"
    working_dir = persist_data / "apps" / "ok-nte" / "working"
    working_dir.mkdir(parents=True)
    version_dir.mkdir(parents=True)
    (version_dir / "ok-nte.exe").touch()
    real_body_exe = working_dir / "ok-nte.exe"
    real_body_exe.touch()

    _create_dir_link(version_dir / "data", persist_data)
    current_link = tmp_path / "apps" / "ok-nte" / "current"
    _create_dir_link(current_link, version_dir)

    # 另一个独立安装目录的同名进程，绝不能被误匹配。
    other_exe = tmp_path / "other" / "data" / "apps" / "ok-nte" / "working" / "ok-nte.exe"
    other_exe.parent.mkdir(parents=True)
    other_exe.touch()

    manager = OkNteProcessManager(
        OkNteConfig(
            Info={"RootPath": current_link},
            Script={
                "ScriptPath": current_link / "ok-nte.exe",
                "IfTrackProcess": True,
                "TrackProcessExe": str(real_body_exe),
            },
        )
    )

    # TrackProcessExe 指向解析后的默认本体路径时，仍应视为默认自动目标。
    assert manager._custom_target() is None

    # cleanup_executables 应同时包含逻辑路径与解析后的真实路径，且无重复。
    cleanup = manager.cleanup_executables()
    assert len(cleanup) == len(set(cleanup))
    assert (version_dir / "ok-nte.exe").resolve() in cleanup
    assert runtime_executables(manager.root)[0] in cleanup
    assert real_body_exe.resolve() in cleanup

    # 无论是完全解析的 persist 路径，还是只解开 current 层的中间路径，都应立即识别本体进程。
    intermediate_exe = version_dir / "data" / "apps" / "ok-nte" / "working" / "ok-nte.exe"
    for reported_exe in (real_body_exe, intermediate_exe):
        other_proc = SimpleNamespace(
            pid=11111,
            as_dict=lambda *, attrs: {
                "exe": str(other_exe),
                "cmdline": ["ok-nte.exe"],
                "create_time": 1005.0,
            },
        )
        body_proc = SimpleNamespace(
            pid=os.getpid(),
            as_dict=lambda *, attrs, path=str(reported_exe): {
                "exe": path,
                "cmdline": ["ok-nte.exe"],
                "create_time": 1005.0,
            },
        )
        monkeypatch.setattr(
            process_manager.psutil,
            "process_iter",
            lambda procs=(other_proc, body_proc): list(procs),
        )
        await manager.search_runtime_process(timeout_seconds=1.0, min_create_time=1000.0)
        assert manager.target_process is body_proc
        assert manager._target_info is not None
        assert manager._target_info.exe == str(reported_exe)

    # 纯负例：仅存在另一安装目录的同名进程时，绝不能命中。
    only_other_proc = SimpleNamespace(
        pid=22222,
        as_dict=lambda *, attrs: {
            "exe": str(other_exe),
            "cmdline": ["ok-nte.exe"],
            "create_time": 1005.0,
        },
    )
    monkeypatch.setattr(
        process_manager.psutil,
        "process_iter",
        lambda: [only_other_proc],
    )
    with pytest.raises(RuntimeError, match="未找到 OK-NTE 本体进程"):
        await manager.search_runtime_process(timeout_seconds=0.05, min_create_time=1000.0)
