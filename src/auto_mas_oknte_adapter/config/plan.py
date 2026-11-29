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

"""OK-NTE 计划表配置与专项计划 key。"""

from __future__ import annotations

import calendar
from copy import deepcopy
from datetime import datetime
from typing import Any, Literal

from auto_mas_core import PlanEntry
from auto_mas_core.host.config import (
    ConfigGroup,
    DeclarativeBlock,
    PluginBlock,
    Virtual,
    virtual_field,
)
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import BaseModel, Field, field_validator

PLAN_ROTATE_DAYS_MAX = 31
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
ROTATION_DAYS = tuple(f"Day{i}" for i in range(1, PLAN_ROTATE_DAYS_MAX + 1))


class OkNtePlanKey(BaseModel):
    """当天日常配置覆写；快捷与详细编辑共享同一份原生参数。"""

    Configs: dict[str, dict[str, Any]] = Field(
        default_factory=lambda: {
            "DailyRoutineTask.json": {
                "Routine Items": [
                    {"id": "daily_anomaly", "enabled": True},
                    {"id": "daily_anomaly_hunter", "enabled": False},
                ]
            },
            "DailyRoutineTaskConfigs.json": {
                "daily_anomaly": {
                    "目标消耗体力": 180,
                    "任务类型": "经验与甲硬币",
                    "具体奖励目标": "角色经验",
                    "异能材料序号": 1,
                    "弧盘材料序号": 1,
                    "空幕序号": 1,
                    "循环模式": "停用",
                },
                "daily_anomaly_hunter": {"目标消耗体力": 180, "追猎目标": "音霸魔王"},
            },
        }
    )

    @field_validator("Configs")
    @classmethod
    def validate_daily_files(cls, value: dict[str, dict[str, Any]]):
        if set(value) - {"DailyRoutineTask.json", "DailyRoutineTaskConfigs.json"}:
            raise ValueError("日常计划仅支持日常任务配置")
        return value


class PlanDaysConfig(PlanEntry):
    """计划槽位以星期和 DayN 配置分组保存，按当前模式选择生效槽位。"""

    @staticmethod
    def day_group_of(day: str) -> str | None:
        if day in calendar.day_name:
            return day
        if day.isdigit() and 1 <= int(day) <= PLAN_ROTATE_DAYS_MAX:
            return f"Day{int(day)}"
        return None

    def rotate_days(self) -> int:
        return getattr(self, "Info").RotateDays

    def rotate_group(self, now: datetime) -> str:
        return f"Day{now.date().toordinal() % self.rotate_days() + 1}"

    def current_group(self, now: datetime) -> str:
        mode = getattr(self, "Info").Mode
        if mode == "ALL":
            return "ALL"
        if mode == "Weekly":
            return now.strftime("%A")
        if mode == "Rotate":
            return self.rotate_group(now)
        raise ValueError("非法的计划表模式")


class OkNtePlanConfig(PlanDaysConfig):
    """按北京时间 05:00 切日，叠加当日任务设置。"""

    ui_blocks = (
        DeclarativeBlock(("Info",)),
        PluginBlock("plan", fallback_groups=("ALL", *WEEKDAYS, *ROTATION_DAYS)),
    )

    def current_group(self, now: datetime) -> str:
        # 异环按北京时间凌晨五点切日，周计划和多天轮换使用同一边界。
        return super().current_group(now.astimezone(_utils_constants.UTC3))

    def get_current_key(self) -> dict[str, Any]:
        key = getattr(
            self, self.current_group(datetime.now(tz=_utils_constants.UTC3))
        ).Key
        return key.model_dump(exclude_none=True)

    class DayFields(ConfigGroup):
        Key: OkNtePlanKey = Field(
            default_factory=OkNtePlanKey, description="体力计划参数"
        )

    ALL: DayFields = Field(default_factory=DayFields)
    Monday: DayFields = Field(default_factory=DayFields)
    Tuesday: DayFields = Field(default_factory=DayFields)
    Wednesday: DayFields = Field(default_factory=DayFields)
    Thursday: DayFields = Field(default_factory=DayFields)
    Friday: DayFields = Field(default_factory=DayFields)
    Saturday: DayFields = Field(default_factory=DayFields)
    Sunday: DayFields = Field(default_factory=DayFields)
    Day1: DayFields = Field(default_factory=DayFields)
    Day2: DayFields = Field(default_factory=DayFields)
    Day3: DayFields = Field(default_factory=DayFields)
    Day4: DayFields = Field(default_factory=DayFields)
    Day5: DayFields = Field(default_factory=DayFields)
    Day6: DayFields = Field(default_factory=DayFields)
    Day7: DayFields = Field(default_factory=DayFields)
    Day8: DayFields = Field(default_factory=DayFields)
    Day9: DayFields = Field(default_factory=DayFields)
    Day10: DayFields = Field(default_factory=DayFields)
    Day11: DayFields = Field(default_factory=DayFields)
    Day12: DayFields = Field(default_factory=DayFields)
    Day13: DayFields = Field(default_factory=DayFields)
    Day14: DayFields = Field(default_factory=DayFields)
    Day15: DayFields = Field(default_factory=DayFields)
    Day16: DayFields = Field(default_factory=DayFields)
    Day17: DayFields = Field(default_factory=DayFields)
    Day18: DayFields = Field(default_factory=DayFields)
    Day19: DayFields = Field(default_factory=DayFields)
    Day20: DayFields = Field(default_factory=DayFields)
    Day21: DayFields = Field(default_factory=DayFields)
    Day22: DayFields = Field(default_factory=DayFields)
    Day23: DayFields = Field(default_factory=DayFields)
    Day24: DayFields = Field(default_factory=DayFields)
    Day25: DayFields = Field(default_factory=DayFields)
    Day26: DayFields = Field(default_factory=DayFields)
    Day27: DayFields = Field(default_factory=DayFields)
    Day28: DayFields = Field(default_factory=DayFields)
    Day29: DayFields = Field(default_factory=DayFields)
    Day30: DayFields = Field(default_factory=DayFields)
    Day31: DayFields = Field(default_factory=DayFields)

    class InfoFields(ConfigGroup):
        Name: str = Field(default="新 OkNte 计划表", description="计划表名称")
        Mode: Literal["ALL", "Weekly", "Rotate"] = Field(
            default="Weekly", description="计划模式"
        )
        RotateDays: int = Field(default=7, ge=1, le=31, description="轮换天数")

    Info: InfoFields = Field(default_factory=InfoFields)

    class Metadata(PlanEntry.Info):
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("info.name")
    def plugin_name(self) -> str:
        """向宿主提供已有计划表名称。"""
        return self.Info.Name

    @classmethod
    def normalize_payload(cls, data: dict[str, Any]) -> dict[str, Any]:
        """兼容历史 `Days` 槽位与宿主通用 `info.name`，显式新槽位优先。"""
        normalized = deepcopy(data)
        days = normalized.pop("Days", None)
        if isinstance(days, dict):
            for day, value in days.items():
                day_str = str(day)
                group = "ALL" if day_str == "ALL" else cls.day_group_of(day_str)
                if group is not None and group not in normalized:
                    normalized[group] = value
        info_meta = normalized.get("info")
        if isinstance(info_meta, dict) and "name" in info_meta:
            name_val = info_meta.pop("name")
            if isinstance(name_val, str) and name_val.strip():
                info_group = normalized.setdefault("Info", {})
                if isinstance(info_group, dict) and "Name" not in info_group:
                    info_group["Name"] = name_val
        return normalized

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            type(self).normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )
