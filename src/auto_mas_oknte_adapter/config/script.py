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

"""OK-NTE 托管配置，保留原字段名并暴露插件用户集合。"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path as NativePath
from typing import Annotated, Any, ClassVar, Literal

from auto_mas_core import Plugin, ScriptEntry, ui_visibility
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    UiVisibility,
    Virtual,
    collection,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_types import (
    STANDARD_BLOCKED_DIRS,
    CliArgumentListString,
    CliArgumentString,
    FilePath,
    FolderPath,
    path_policy,
)
from auto_mas_core.host.models_config_shared import (
    none_as,
)
from auto_mas_core.host.utils import get_logger
from pydantic import Field

from ..client_binding import ClientBinding
from .user import OkNteUserConfig


# 旧配置转换归本专项维护，不调用宿主私有迁移函数。
def _migrate_oknte_launch_mode_default(data: dict) -> tuple[dict, bool]:
    """为存量 OK-NTE 脚本固化升级前的启动方式「启动器界面」。

    ``Game.LaunchMode`` 是新增字段且类默认值定为 ``Autoplay``（静默启动）；
    升级前的存量脚本配置里没有该键，若不补值会随新默认落到 ``Autoplay``，
    而升级前「任务前启动游戏」走的只有「打开启动器界面 + 点开始游戏」这一条
    路——静默启动不驱动启动器弹窗、也不驱动游戏更新，直接改默认会让这部分
    用户从「能跑」变「启动失败」。故 load 前缺键注入升级前的 ``LauncherUi``；
    Game 段缺失（手工编辑/截断文件）同样按存量处理；Game 段损坏（非 dict）
    时跳过注入交给 load 的纠错路径重建，不在此崩掉启动。显式保存过该键的
    配置原样保留；新建托管由类默认落盘 ``Autoplay``，不走此路径。

    Returns:
        (迁移后的配置字典, 是否发生了注入)
    """
    normalized_data = deepcopy(data) if isinstance(data, dict) else {}
    if "Game" not in normalized_data:
        normalized_data["Game"] = {}
    game = normalized_data["Game"]
    if isinstance(game, dict) and "LaunchMode" not in game:
        game["LaunchMode"] = "LauncherUi"
        return normalized_data, True
    return normalized_data, False


logger = get_logger("OK-NTE 配置")


def _merge_collection_payload(
    legacy_payload: Any, current_payload: Any
) -> tuple[Any, list[str]]:
    """当 UserData 与 users 同时出现时按 UID 合并，冲突优先保留 users。"""
    if not isinstance(legacy_payload, dict):
        return current_payload, []
    if not isinstance(current_payload, dict):
        return legacy_payload, []

    merged = deepcopy(current_payload)
    conflicts: list[str] = []

    if "order" in legacy_payload or "order" in current_payload:
        current_order = list(merged.get("order") or [])
        seen = {
            item.get("uid")
            for item in current_order
            if isinstance(item, dict) and item.get("uid") is not None
        }
        for item in legacy_payload.get("order") or []:
            if not isinstance(item, dict):
                continue
            uid = item.get("uid")
            if uid in seen:
                conflicts.append(str(uid))
            else:
                current_order.append(deepcopy(item))
                if uid is not None:
                    seen.add(uid)
        merged["order"] = current_order

    if "data" in legacy_payload or "data" in current_payload:
        current_data = dict(merged.get("data") or {})
        for uid, entry in (legacy_payload.get("data") or {}).items():
            if uid in current_data:
                if str(uid) not in conflicts:
                    conflicts.append(str(uid))
            else:
                current_data[uid] = deepcopy(entry)
        merged["data"] = current_data
    else:
        for uid, entry in legacy_payload.items():
            if uid in ("order", "instances"):
                continue
            if uid in merged:
                if str(uid) not in conflicts:
                    conflicts.append(str(uid))
            else:
                merged[uid] = deepcopy(entry)

    return merged, conflicts


class OkNteConfig(ScriptEntry):
    """OK-NTE 配置（ok-script 线）"""

    game: Annotated[
        ClientBinding,
        ui(
            visibility=lambda entry: (
                UiVisibility.SHOW if entry.Game.Enabled else UiVisibility.HIDE
            )
        ),
    ] = Field(default_factory=ClientBinding)

    related_config: ClassVar = {}

    class GameFields(ConfigGroup):
        AccountSwitch: bool = Field(
            default_factory=lambda: False,
            description="运行前强制切换账号（依赖游戏配置启用；用户未填手机号时不切换）",
        )

        Arguments: CliArgumentString = Field(
            description="游戏启动参数", default_factory=lambda: ""
        )

        CloseOnFinish: bool = Field(
            description="任务结束后是否关闭游戏", default_factory=lambda: True
        )

        ClosePolicyMigrationVersion: Annotated[
            int, Field(ge=0, le=1), ui(visibility=UiVisibility.HIDE)
        ] = Field(default=1, description="独立关闭游戏策略迁移版本")

        Enabled: bool = Field(
            description="游戏相关功能是否启用", default_factory=lambda: False
        )

        IfForceClose: bool = Field(
            description="是否强制关闭游戏进程", default_factory=lambda: True
        )

        LaunchBeforeTask: bool = Field(
            description="任务开始前是否由 MAS 启动游戏", default_factory=lambda: False
        )

        LaunchMode: Literal["Autoplay", "LauncherUi"] = Field(
            default_factory=lambda: "Autoplay",
            description="静默启动（Autoplay）= 启动器带 /autoplay 拉起，不点按钮；启动器界面启动（LauncherUi）= 打开启动器界面，由 OCR 点「开始游戏」及其弹窗/更新分支。",
        )

        Path: FilePath = Field(
            default_factory=lambda: None,
            description="异环直启 HTGame.exe 会卡界面，此路径为启动器 exe（NTELauncher/NTEGame.exe），旧值为 HTGame.exe 时运行时自动反推同安装根下的启动器",
        )

        ProcessName: str = Field(description="游戏进程名称", default_factory=lambda: "")

        Type: Literal["Client", "URL"] = Field(
            description="类型: PC端, URL协议", default_factory=lambda: "Client"
        )

        URL: str = Field(description="自定义协议URL", default_factory=lambda: "")

        WaitTime: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            description="游戏等待启动时间", default_factory=lambda: 60
        )

    Game: GameFields = Field(default_factory=GameFields)

    class InfoFields(ConfigGroup):
        Name: str = Field(
            description="托管名称", default_factory=lambda: "新 OK-NTE 托管"
        )

        RootPath: FolderPath = Field(
            description="脚本根目录", default_factory=lambda: None
        )

    Info: InfoFields = Field(default_factory=InfoFields)

    class RunFields(ConfigGroup):
        HardTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 120,
            description="单账号运行总时限（分钟），包含等待和全部重试",
        )

        ProxyTimesLimit: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            description="每日代理次数限制", default_factory=lambda: 0
        )

        RunTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            description="日志超时限制", default_factory=lambda: 120
        )

        RunTimesLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            description="重试次数限制", default_factory=lambda: 1
        )

        failure_replay_enabled: Annotated[bool, ui(span=8)] = Field(
            default=False, description="OBS 失败回放"
        )

    Run: RunFields = Field(default_factory=RunFields)

    @ui_visibility("Run.failure_replay_enabled")
    def _failure_replay_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if Plugin.services.get("obs.save_replay") is not None
            else UiVisibility.HIDE
        )

    class ScriptFields(ConfigGroup):
        Arguments: CliArgumentListString = Field(
            default_factory=lambda: "",
            description="OkNte 运行参数建议由账号配置（-t / -e 由账号配置 Task 决定），但仍保留高级参数入口",
        )

        ConfigPath: Annotated[
            NativePath | None,
            path_policy(kind="any", blocked_dirs=STANDARD_BLOCKED_DIRS),
        ] = Field(description="配置文件路径", default_factory=lambda: None)

        ConfigPathMode: Literal["File", "Folder"] = Field(
            description="配置文件类型: 单个文件, 文件夹",
            default_factory=lambda: "Folder",
        )

        ErrorLog: str = Field(
            description="错误时日志",
            default_factory=lambda: (
                "connected:False|Resolution Error|Timed out waiting for game process|Timed out waiting for launcher process"
            ),
        )

        ErrorLogMode: Literal["Split", "Regex"] = Field(
            description="错误时日志匹配模式: 关键字子串包含, 正则表达式",
            default_factory=lambda: "Split",
        )

        IfTrackProcess: bool = Field(
            description="是否追踪脚本子进程", default_factory=lambda: True
        )

        LogPath: Annotated[
            NativePath | None,
            path_policy(kind="file", blocked_dirs=STANDARD_BLOCKED_DIRS),
        ] = Field(description="日志文件路径", default_factory=lambda: None)

        LogPathFormat: str = Field(
            description="日志文件名格式", default_factory=lambda: ""
        )

        LogTimeEnd: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            description="日志时间戳结束位置", default_factory=lambda: 23
        )

        LogTimeFormat: str = Field(
            description="日志时间戳格式", default_factory=lambda: "%Y-%m-%d %H:%M:%S,%f"
        )

        LogTimeStart: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            description="日志时间戳开始位置", default_factory=lambda: 1
        )

        ScriptPath: FilePath = Field(
            description="脚本可执行文件路径", default_factory=lambda: None
        )

        SuccessLog: str = Field(
            description="成功时日志",
            default_factory=lambda: "Successfully Executed Task|任务执行完成",
        )

        SuccessLogMode: Literal["Split", "Regex"] = Field(
            description="成功时日志匹配模式: 关键字子串包含, 正则表达式",
            default_factory=lambda: "Split",
        )

        TrackProcessCmdline: CliArgumentString = Field(
            description="追踪进程启动命令行参数", default_factory=lambda: ""
        )

        TrackProcessExe: str = Field(
            description="追踪进程文件路径", default_factory=lambda: ""
        )

        TrackProcessName: str = Field(
            description="追踪进程名称", default_factory=lambda: ""
        )

        UpdateConfigMode: Literal["Never", "Success", "Failure", "Always"] = Field(
            description="更新配置时机, 从不, 仅成功时, 仅失败时, 任务结束时",
            default_factory=lambda: "Always",
        )

    Script: ScriptFields = Field(default_factory=ScriptFields)
    users: ConfigCollection[OkNteUserConfig] = collection(OkNteUserConfig)

    class Metadata(ScriptEntry.Info):
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("info.name")
    def plugin_name(self) -> str:
        """向宿主提供已有托管名称。"""
        return self.Info.Name

    @property
    def UserData(self) -> ConfigCollection[OkNteUserConfig]:
        """供迁入业务继续使用同一账号集合。"""
        return self.users

    @classmethod
    def normalize_payload(cls, data: dict[str, Any]) -> dict[str, Any]:
        """迁移历史 UserData、LaunchMode 与关闭策略字段，保留 UID 与顺序。"""
        normalized = deepcopy(data)
        if "UserData" in normalized:
            legacy_users = normalized.pop("UserData")
            if "users" in normalized:
                merged, conflicts = _merge_collection_payload(
                    legacy_users, normalized["users"]
                )
                normalized["users"] = merged
                if conflicts:
                    logger.warning(
                        "OkNteConfig 同时存在 UserData 与 users，冲突 UID 保留 users："
                        + "、".join(conflicts)
                    )
            else:
                normalized["users"] = legacy_users
        sub_info = normalized.get("SubConfigsInfo")
        if isinstance(sub_info, dict) and "UserData" in sub_info:
            legacy_sub = sub_info.pop("UserData")
            if "users" not in sub_info:
                sub_info["users"] = legacy_sub

        normalized, _ = _migrate_oknte_launch_mode_default(normalized)
        game = normalized.get("Game")
        if isinstance(game, dict) and not game.get("ClosePolicyMigrationVersion"):
            if not game.get("Enabled", False):
                game["CloseOnFinish"] = False
            game["ClosePolicyMigrationVersion"] = 1
        return normalized

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        """在集合激活边界转换旧配置文档。"""
        await super()._activate_from_payload(
            type(self).normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )
