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

"""OK-NTE 账号配置，账号字段由宿主统一读取，旧数据按字段迁移。"""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal, NamedTuple
from uuid import UUID

from auto_mas_core import TagItem, UserEntry
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    UiVisibility,
    collection,
    encrypted,
    legacy,
    ref,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_types import FilePath, WindowsNameString
from auto_mas_core.host.models_config_queue import Webhook
from auto_mas_core.host.models_config_shared import (
    AccountRunFields,
    AccountRunStatusFields,
    none_as,
)
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import Field, model_validator

from ..client_binding import AccountClientBinding
from .plan import OkNtePlanConfig


# 专项自行生成账号标签，不依赖宿主私有展示函数。
def _tag_last_status(status: object) -> str:
    """「上次」标签文案。存储值的默认是「未知」，但从没跑过的用户显示「未知」很怪，
    页面上写成「未运行」；其余状态（成功 / 失败 / 运行中）原样。"""

    text = str(status or "").strip()
    return "未运行" if text in ("", "未知") else text


def _tag_notes(config: Any) -> dict:
    """备注标签。"""
    notes = config.info.notes
    return {
        "text": (f"备注：{notes}" if len(notes) <= 20 else f"备注：{notes[:20]}..."),
        "color": "default",
    }


def _tag_remained_days(config: Any) -> dict:
    """剩余天数标签。"""
    remained_day = config.info.remained_day
    if remained_day == -1:
        tag_color = "default"
    elif remained_day == 0:
        tag_color = "red"
    elif remained_day <= 3:
        tag_color = "orange"
    elif remained_day <= 7:
        tag_color = "yellow"
    elif remained_day <= 30:
        tag_color = "blue"
    else:
        tag_color = "green"
    return {
        "text": (
            f"剩余天数：{remained_day}天" if remained_day >= 0 else "剩余天数：无期限"
        ),
        "color": tag_color,
    }


class _LegacyAccountInfo(NamedTuple):
    """待移除。仅供旧版 UserData 的 Python 读取方使用，不进入配置模型。"""

    Name: str
    PlanMode: UUID | Literal["Fixed"]


class OkNteUserConfig(UserEntry):
    """OK-NTE 账号配置（ok-script 线）"""

    game: Annotated[
        AccountClientBinding, ui(visibility=lambda entry: entry._game_visibility())
    ] = Field(default_factory=AccountClientBinding)

    def _game_visibility(self) -> UiVisibility:
        script = self.parent.parent if self.parent is not None else None
        return (
            UiVisibility.SHOW
            if script is not None and script.Game.Enabled
            else UiVisibility.HIDE
        )

    related_config: ClassVar = {}

    OKNTE_TASK_BOOK: ClassVar[dict[int, str]] = {
        1: "启动游戏",
        2: "日常任务",
        3: "自动钓鱼",
        4: "异象界域",
        5: "异象追猎",
        6: "音游",
        7: "店长特供",
        8: "粉爪大劫案",
        9: "呗果智能体",
        10: "自动小旋风",
        11: "九百九十九夜",
        12: "自动战斗检测诊断",
        13: "诊断",
        14: "日常领取",
        15: "羁遇赠礼",
        16: "一咖舍",
        17: "喷泉签到",
        18: "异象家具",
        19: "影院约会",
    }

    class DataFields(AccountRunFields, AccountRunStatusFields):
        LastTaskIndex: Annotated[int, Field(ge=0, le=9999)] = Field(
            description="上次运行的 ok-nte 任务序号（-t N）",
            default_factory=lambda: 0,
        )

    Data: DataFields = Field(default_factory=DataFields)

    @model_validator(mode="before")
    @classmethod
    def _prepare_input(cls, value):
        """旧版同时保存了基类默认值和专项设置，读取专项实际使用的值。"""
        if isinstance(value, dict) and ("Info" in value or "Notify" in value):
            value = dict(value)
            if isinstance(value.get("Info"), dict) and isinstance(
                value.get("info"), dict
            ):
                metadata = dict(value["info"])
                for old, current in (
                    ("Base", "mode"),
                    ("Mode", "mode"),
                    ("IfQuickConfig", "if_quick_config"),
                ):
                    if old in value["Info"]:
                        metadata.pop(current, None)
                value["info"] = metadata
            if "Notify" in value:
                value.pop("notify", None)
        return super()._prepare_input(value)

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            type(self)._prepare_input(payload), regenerate_uuids=regenerate_uuids
        )

    class InfoFields(UserEntry.Info):
        name: Annotated[WindowsNameString, legacy(group="Info", name="Name")] = Field(
            default_factory=lambda: "新账号", description="账号名称"
        )
        notes: Annotated[
            str, legacy(group="Info", name="Notes"), ui(widget="textarea")
        ] = Field(default_factory=lambda: "无", description="备注")
        remained_day: Annotated[
            int,
            Field(ge=-1, le=9999),
            none_as(-1),
            legacy(group="Info", name="RemainedDay"),
        ] = Field(default_factory=lambda: -1, description="剩余天数")
        enabled: Annotated[bool, legacy(group="Info", name="Status")] = Field(
            default_factory=lambda: True, description="是否启用"
        )
        id: Annotated[str, encrypted(), legacy(group="Info", name="Id")] = Field(
            description="账号", default_factory=lambda: ""
        )
        password: Annotated[str, encrypted(), legacy(group="Info", name="Password")] = (
            Field(description="密码", default_factory=lambda: "")
        )
        if_script_after_task: Annotated[
            bool, legacy(group="Info", name="IfScriptAfterTask")
        ] = Field(default_factory=lambda: False, description="是否在任务后执行脚本")
        if_script_before_task: Annotated[
            bool, legacy(group="Info", name="IfScriptBeforeTask")
        ] = Field(default_factory=lambda: False, description="是否在任务前执行脚本")
        script_after_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptAfterTask")
        ] = Field(default_factory=lambda: None, description="任务后脚本路径")
        script_before_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptBeforeTask")
        ] = Field(default_factory=lambda: None, description="任务前脚本路径")
        plan_mode: Annotated[
            UUID | Literal["Fixed"],
            ref(
                "PlanConfig",
                default="Fixed",
                allow_values=("Fixed",),
                entry_types=(OkNtePlanConfig,),
                display_field="Info.Name",
            ),
            legacy(group="Info", name="PlanMode"),
        ] = Field(default="Fixed", description="固定配置或 OkNte 计划表")
        mode: Annotated[
            Literal["shared", "independent", "native"],
            legacy(
                group="Info",
                name="Mode",
                convert=_utils_constants.normalize_base_source,
            ),
            legacy(group="Info", name="Base"),
        ] = Field(
            description="base 来源（shared=共享、independent=独立、native=脚本原生配置）",
            default_factory=lambda: "shared",
        )
        if_quick_config: Annotated[bool, legacy(group="Info", name="IfQuickConfig")] = (
            Field(
                description="是否启用覆写常规配置（与配置来源独立）",
                default_factory=lambda: True,
            )
        )
        server: Annotated[Literal["官服"], legacy(group="Info", name="Resource")] = (
            Field(default_factory=lambda: "官服", description="游戏服务器")
        )

    info: InfoFields = Field(default_factory=InfoFields)

    @property
    def Info(self) -> _LegacyAccountInfo:
        """兼容旧宿主的账号恢复检查。改读 info.name 和 info.plan_mode 后移除。"""
        return _LegacyAccountInfo(self.info.name, self.info.plan_mode)

    class NotifyFields(UserEntry.Notify):
        if_send_statistic: Annotated[
            bool,
            legacy(group="Notify", name="IfSendStatistic"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(description="是否发送统计信息", default_factory=lambda: False)
        push_log_mode: Annotated[
            Literal["关闭", "逐条", "汇总"],
            legacy(
                group="Notify",
                name="PushLogEnabled",
                convert=lambda value: "关闭" if value is False else "汇总",
            ),
            legacy(group="Notify", name="PushLogMode"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(
            default_factory=lambda: "汇总",
            description="任务报告节点详情的推送模式（log_box 采集的关键节点）： 关闭 = 不采集；逐条 = 采集并逐条带回时间戳；汇总 = 采集并按状态聚合",
        )

    notify: NotifyFields = Field(default_factory=NotifyFields)

    class TaskFields(ConfigGroup):
        ExitOnFinish: bool = Field(
            description="任务结束后退出（-e）", default_factory=lambda: True
        )

        TaskIndex: Annotated[int, Field(ge=1, le=19), none_as(1)] = Field(
            default_factory=lambda: 2,
            description="ok-nte.exe -t N -e；新版上游 DailyRoutineTask 是 -t 2",
        )

    Task: TaskFields = Field(default_factory=TaskFields)
    custom_webhooks: Annotated[
        ConfigCollection[Webhook], legacy(group="", name="Notify_CustomWebhooks")
    ] = collection(Webhook)

    def getTags(self) -> list[dict[str, str]]:
        tags = []
        last_status = self.Data.LastProxyStatus
        tags.append(
            {
                "text": f"上次：{_tag_last_status(last_status)}",
                "color": "red" if last_status == "失败" else "green",
            }
        )
        last_task_index = int(self.Data.LastTaskIndex or 0)
        task_label = self.OKNTE_TASK_BOOK.get(last_task_index, "未知")
        tags.append({"text": f"任务：{task_label}", "color": "orange"})
        tags.append(_tag_remained_days(self))
        tags.append(_tag_notes(self))
        return tags

    @virtual_field("info.tags")
    def compute_tags(self) -> list[TagItem]:
        try:
            return [TagItem(**item) for item in self.getTags()]
        except Exception as exc:
            return [TagItem(text=str(exc), color="red")]
