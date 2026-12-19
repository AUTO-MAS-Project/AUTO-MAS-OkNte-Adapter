import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from auto_mas_oknte_adapter import auto_proxy
from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask, _load_nte_launcher_path
from auto_mas_oknte_adapter.tools import launcher_start


@pytest.fixture(
    params=[
        ("NTELauncher.exe", "NTELauncher", "NTEGame.exe"),
        ("NTEGlobalLauncher.exe", "NTEGlobal", "NTEGlobalGame.exe"),
        ("NTETWLauncher.exe", "NTETW", "NTETWGame.exe"),
    ]
)
def region(request, tmp_path):
    shell, subdir, window = request.param
    return tmp_path / shell, tmp_path / subdir / window


@pytest.fixture
def worker():
    info = SimpleNamespace(type="client", path=None, launch_path=None)
    device = SimpleNamespace(control=SimpleNamespace(config=SimpleNamespace(info=info)))
    task = Mock(spec=AutoProxyTask, device=device, user_config=None)
    task._resolve_launcher_path = AutoProxyTask._resolve_launcher_path.__get__(task)
    return task


def test_shell_process_paths(region):
    shell, window = region
    for path in (shell, window.parent / shell.name.upper()):
        assert launcher_start.launcher_process_paths(path) == (path, window)


def test_find_game_hwnd(tmp_path, monkeypatch):
    find = Mock()
    monkeypatch.setattr(launcher_start, "_find_process_hwnd", find)
    client = tmp_path / "Custom.exe"
    launcher_start._find_game_hwnd(client)
    launcher_start._find_game_hwnd()
    assert find.call_args_list == [
        call("Custom.exe", exe_path=client),
        call("HTGame.exe", exe_path=None),
    ]


@pytest.mark.parametrize("layout", ["Client", "hd/Client"])
def test_launcher_precedence(worker, region, tmp_path, layout):
    shell, window = region
    info = worker.device.control.config.info
    info.path = tmp_path / layout / "WindowsNoEditor/HT/Binaries/Win64/HTGame.exe"
    info.path.parent.mkdir(parents=True)
    info.path.touch()
    info.launch_path = tmp_path / "explicit.exe"
    shell.touch()
    assert worker._resolve_launcher_path() == shell
    window.parent.mkdir()
    window.touch()
    assert worker._resolve_launcher_path() == window
    info.launch_path.touch()
    assert worker._resolve_launcher_path() == info.launch_path


def test_script_launcher_paths(region, tmp_path):
    shell, window = region
    config = tmp_path / "LauncherTask.json"

    def load(path):
        config.write_text(json.dumps({"Launcher Path": str(path)}), encoding="utf8")
        return _load_nte_launcher_path(config)

    assert load(shell) == shell
    assert load(window) == window
    assert load(shell.name) is None
    assert load(tmp_path / window.name) is None
    assert load(window.parent / "Other.exe") is None


async def test_client_validation(worker, region, tmp_path, monkeypatch):
    shell, window = region
    shell.touch()
    info = worker.device.control.config.info
    info.launch_path = shell
    worker.script_config = Mock()
    worker.script_config.Info.RootPath = tmp_path
    worker.script_config.Script.ScriptPath = shell
    worker.script_config.Game.Type = "Client"
    worker.cur_user_config = Mock()
    worker.task_info = SimpleNamespace(is_queue_task=False)
    worker.native_base = False
    worker.plan_active = False
    worker.game_manager = Mock()
    monkeypatch.setattr(auto_proxy, "task_argument", Mock(return_value="daily"))
    running = AsyncMock(return_value=True)
    monkeypatch.setattr(auto_proxy, "has_process_window", running)

    for path in (shell, window):
        info.path = path.with_name(path.name.upper())
        message = await AutoProxyTask.check(worker)
        assert "游戏可执行文件不能填异环启动器" in message
        with pytest.raises(RuntimeError) as error:
            await AutoProxyTask._mas_launch_game_before_task(worker)
        assert str(error.value) == message
    running.assert_not_awaited()

    info.path = tmp_path / "Custom.exe"
    assert await AutoProxyTask.check(worker) is None
    await AutoProxyTask._mas_launch_game_before_task(worker)
    running.assert_awaited_once_with("Custom.exe", exe=str(info.path))


async def test_shell_cleanup(worker, region, monkeypatch):
    shell, window = region
    shell.touch()
    worker.device.control.config.info.launch_path = shell
    kill = AsyncMock()
    monkeypatch.setattr(auto_proxy.process, "kill_process", kill)
    await AutoProxyTask._kill_launcher_process(worker, use_script_fallback=False)
    assert kill.await_args_list == [
        call(shell, kill_tree=False),
        call(window, kill_tree=False),
    ]


@pytest.mark.parametrize("window_name", ["NTEGlobalGame.exe", "NTETWGame.exe"])
def test_legacy_ntelauncher_dir_still_recognized(worker, tmp_path, window_name):
    client = tmp_path / "Client/WindowsNoEditor/HT/Binaries/Win64/HTGame.exe"
    client.parent.mkdir(parents=True)
    client.touch()
    legacy = tmp_path / "NTELauncher" / window_name
    legacy.parent.mkdir()
    legacy.touch()
    worker.device.control.config.info.path = client
    assert worker._resolve_launcher_path(use_script_fallback=False) == legacy

    config = tmp_path / "LauncherTask.json"
    config.write_text(json.dumps({"Launcher Path": str(legacy)}), encoding="utf8")
    assert _load_nte_launcher_path(config) == legacy


async def test_same_path_direct_launch_does_not_kill_game_on_cleanup(
    worker, tmp_path, monkeypatch
):
    client = tmp_path / "hd/Client/WindowsNoEditor/HT/Binaries/Win64/HTGame.exe"
    client.parent.mkdir(parents=True)
    client.touch()
    info = worker.device.control.config.info
    info.path = client
    info.launch_path = client
    worker.script_config = SimpleNamespace(
        Game=SimpleNamespace(Enabled=True, Type="Client")
    )
    worker.oknte_process_manager = SimpleNamespace(
        kill=AsyncMock(),
        cleanup_executables=Mock(return_value=[]),
        confirm_stopped=AsyncMock(return_value=True),
    )
    worker._kill_oknte_process = AutoProxyTask._kill_oknte_process.__get__(worker)
    worker._kill_launcher_process = AutoProxyTask._kill_launcher_process.__get__(worker)
    kill = AsyncMock(return_value=True)
    monkeypatch.setattr(auto_proxy.process, "kill_process", kill)

    assert worker._resolve_launcher_path(use_script_fallback=False) is None
    await AutoProxyTask.kill_managed_process(worker, kill_game=False)
    kill.assert_not_awaited()

    launcher = tmp_path / "NTELauncher/NTEGame.exe"
    launcher.parent.mkdir()
    launcher.touch()
    assert worker._resolve_launcher_path(use_script_fallback=False) == launcher
    await AutoProxyTask.kill_managed_process(worker, kill_game=False)
    assert kill.await_args_list == [call(launcher, kill_tree=False)]
