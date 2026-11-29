#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#   This file is part of AUTO-MAS.
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#   Contact: DLmaster_361@163.com

"""在 Windows 桌面分身子进程里执行的 OK-NTE 动作。

动作名与参数沿用迁入前宿主 ``desktop_session_worker.py`` 的约定：
- ``oknte_switch_account``
- ``oknte_start_game``
- ``oknte_wait_autoplay``
- ``oknte_detect_maintenance``
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from auto_mas_core.host.task_desktop_session_worker import (
    MAINTENANCE_RETURN_CODE,
    GameMaintenanceDetected,
)

PLUGIN_PATH = str(Path(__file__).resolve().parents[1])


def run_action(
    action: str,
    arguments: dict[str, Any],
    *,
    on_log: Callable[[str], None] | None = None,
) -> tuple[int, str | None]:
    """按动作名在分身进程里执行同步 OK-NTE 动作，返回 ``(退出码, stdout 文本)``。"""
    if action == "oknte_detect_maintenance":
        from .tools.launcher_start import detect_game_maintenance_text

        return 0, detect_game_maintenance_text()

    if action == "oknte_switch_account":
        from .tools.account_switch import account_switch

        operation = account_switch
    elif action == "oknte_start_game":
        from .tools.launcher_start import start_game_via_launcher

        operation = start_game_via_launcher
    elif action == "oknte_wait_autoplay":
        from .tools.launcher_start import wait_autoplay_game

        operation = wait_autoplay_game
    else:
        raise RuntimeError(f"未实现的 OK-NTE 分身动作: {action}")

    try:
        return int(not operation(**arguments, on_log=on_log)), None
    except GameMaintenanceDetected as error:
        return MAINTENANCE_RETURN_CODE, error.text


__all__ = ["PLUGIN_PATH", "run_action"]
