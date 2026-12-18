"""启动器界面启动（版本校验 / 正在校验 / 正在更新 / 下载）状态机单测。"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from auto_mas_oknte_adapter.tools import launcher_start

_ACTION_BOX = (1500, 920, 260, 60)
_DOWNLOAD_STATUS_BOX = (200, 1000, 800, 30)


def _patch_launcher_env(
    monkeypatch,
    *,
    frames: list[tuple[float, list[tuple[str, tuple[int, int, int, int]]]]],
    game_ready_after_start_click: bool = True,
):
    """用虚拟时钟与预设 OCR 帧驱动 start_game_via_launcher。"""
    clock = {"now": 0.0}
    index = {"value": 0}
    clicks: list[tuple[str, tuple[int, int, int, int]]] = []
    logs: list[str] = []
    game_ready = {"value": False}

    def read_texts(_hwnd):
        idx = index["value"]
        if idx < len(frames):
            step, items = frames[idx]
            clock["now"] += step
            index["value"] += 1
            return items
        clock["now"] += 2.0
        return frames[-1][1]

    def click_box(_hwnd, box, **_kwargs):
        # 上一次 read_texts 已推进 index，回看刚消费的那一帧
        consumed = frames[min(index["value"] - 1, len(frames) - 1)][1]
        label = next((text for text, item_box in consumed if item_box == box), "")
        clicks.append((label, box))
        if "开始游戏" in label and game_ready_after_start_click:
            game_ready["value"] = True

    monkeypatch.setattr(launcher_start, "IS_WINDOWS", True)
    monkeypatch.setattr(
        launcher_start, "pyautogui", SimpleNamespace(FAILSAFE=True), raising=False
    )
    monkeypatch.setattr(launcher_start, "dismiss_screensaver", lambda: None)
    monkeypatch.setattr(launcher_start, "_wait_launcher_hwnd", lambda *a, **kw: 1001)
    monkeypatch.setattr(launcher_start, "_activate_window", lambda _hwnd: None)
    monkeypatch.setattr(
        launcher_start,
        "_find_game_hwnd",
        lambda *_a, **_kw: 2002 if game_ready["value"] else None,
    )
    monkeypatch.setattr(launcher_start, "_read_texts", read_texts)
    monkeypatch.setattr(launcher_start, "_click_box", click_box)
    monkeypatch.setattr(launcher_start, "_pause", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        launcher_start, "_save_error_screenshot", lambda *_a, **_kw: None
    )
    monkeypatch.setattr(
        launcher_start, "time", SimpleNamespace(monotonic=lambda: clock["now"])
    )
    return clicks, logs, clock


def test_version_check_button_flows_through_preparing_and_download(monkeypatch):
    frames = [
        (0.0, [("版本校验", _ACTION_BOX)]),
        (20.0, [("正在校验", _ACTION_BOX)]),
        (20.0, [("正在更新", _ACTION_BOX)]),
        (
            20.0,
            [
                ("暂停下载", _ACTION_BOX),
                (
                    "资源版本 1.6.7 下载中 22% (131.64M/590.74M) 当前速度 13.16MB/S",
                    _DOWNLOAD_STATUS_BOX,
                ),
            ],
        ),
        (5.0, [("开始游戏", _ACTION_BOX)]),
    ]
    clicks, logs, _ = _patch_launcher_env(monkeypatch, frames=frames)

    assert launcher_start.start_game_via_launcher(
        Path("NTEGame.exe"), on_log=logs.append
    )
    assert [label for label, _ in clicks] == ["版本校验", "开始游戏"]
    assert any("「正在校验」" in line for line in logs)
    assert any("「正在更新」" in line for line in logs)


@pytest.mark.parametrize("preparing_label", ["正在校验", "正在更新"])
def test_preparing_state_extends_deadline_without_download_stall(
    monkeypatch, preparing_label
):
    """无百分比的「正在校验」/「正在更新」持续超过 300s 不应误超时或误补点。"""
    frames = [
        (0.0, [(preparing_label, _ACTION_BOX)]),
        (180.0, [(preparing_label, _ACTION_BOX)]),
        (180.0, [(preparing_label, _ACTION_BOX)]),
        (5.0, [("开始游戏", _ACTION_BOX)]),
    ]
    clicks, logs, _ = _patch_launcher_env(monkeypatch, frames=frames)

    assert launcher_start.start_game_via_launcher(
        Path("NTEGame.exe"), on_log=logs.append
    )
    assert [label for label, _ in clicks] == ["开始游戏"]
    assert sum(1 for line in logs if f"「{preparing_label}」" in line) == 1


def test_version_check_retries_when_swallowed_then_stops_once_preparing(monkeypatch):
    frames = [
        (0.0, [("版本校验", _ACTION_BOX)]),
        (16.0, [("版本校验", _ACTION_BOX)]),
        (20.0, [("正在校验", _ACTION_BOX)]),
        (20.0, [("版本校验", _ACTION_BOX)]),
        (20.0, [("正在更新", _ACTION_BOX)]),
        (5.0, [("开始游戏", _ACTION_BOX)]),
    ]
    clicks, logs, _ = _patch_launcher_env(monkeypatch, frames=frames)

    assert launcher_start.start_game_via_launcher(
        Path("NTEGame.exe"), on_log=logs.append
    )
    assert [label for label, _ in clicks] == ["版本校验", "版本校验", "开始游戏"]


def test_preparing_state_respects_hard_busy_limit_across_missed_ocr(monkeypatch):
    """偶发空 OCR 帧不得重置 busy_since，持续续延仍须触发硬上限。"""
    monkeypatch.setattr(launcher_start, "_BUSY_WAIT_HARD_LIMIT_SECONDS", 60.0)
    monkeypatch.setattr(launcher_start, "_UPDATE_ACTIVE_GRACE_SECONDS", 30.0)
    frames = [
        (0.0, [("正在校验", _ACTION_BOX)]),
        (20.0, [("正在校验", _ACTION_BOX)]),
        (5.0, []),
        (20.0, [("正在校验", _ACTION_BOX)]),
        (20.0, [("正在校验", _ACTION_BOX)]),
    ]
    _, _, clock = _patch_launcher_env(monkeypatch, frames=frames)

    with pytest.raises(RuntimeError, match="启动器「正在校验」超出"):
        launcher_start.start_game_via_launcher(Path("NTEGame.exe"))
    assert clock["now"] == 65.0


def test_launch_timeout_does_not_inherit_update_deadline(monkeypatch):
    """更新完成后恢复「开始游戏」，启动超时应按启动阶段重算而非沿用 2 小时。"""
    monkeypatch.setattr(launcher_start, "_START_GAME_TIMEOUT", 60)
    frames = [
        (0.0, [("版本校验", _ACTION_BOX)]),
        (10.0, [("正在校验", _ACTION_BOX)]),
        (10.0, [("开始游戏", _ACTION_BOX)]),
        (20.0, []),
    ]
    clicks, _, clock = _patch_launcher_env(
        monkeypatch, frames=frames, game_ready_after_start_click=False
    )

    with pytest.raises(RuntimeError, match="等待异环游戏窗口超时"):
        launcher_start.start_game_via_launcher(Path("NTEGame.exe"))
    assert [label for label, _ in clicks] == ["版本校验", "开始游戏"]
    assert clock["now"] < 120.0
