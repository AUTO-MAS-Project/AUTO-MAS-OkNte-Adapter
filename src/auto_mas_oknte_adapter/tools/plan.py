"""专项计划按字段覆写本次运行配置，不保存或下发整份账号副本。"""

import json
from datetime import datetime
from pathlib import Path

from auto_mas_core.host.utils_common import constants as _utils_constants

from auto_mas_oknte_adapter.config_schema import (
    DAILY_ROUTINE_CONFIGS_FILE,
    DAILY_ROUTINE_TASK_FILE,
    DEFAULT_CONFIG_DATA,
    update_oknte_config_data,
)

from ..config import OkNtePlanKey


def _resolve_plan_target(config_dir: Path, name: str) -> Path:
    if config_dir.is_dir():
        key = name.casefold()
        for entry in config_dir.iterdir():
            if entry.name.casefold() == key:
                return entry
    return config_dir / name


def apply_plan(config_dir: Path, key: OkNtePlanKey) -> None:
    now = datetime.now().astimezone()
    for name, patch in key.Configs.items():
        if Path(name).name != name or not name.casefold().endswith(".json"):
            raise ValueError("计划配置文件名无效")
        target = _resolve_plan_target(config_dir, name)
        name_key = name.casefold()
        if name_key == DAILY_ROUTINE_CONFIGS_FILE.casefold():
            weekly = patch.get("anomaly_pilgrimage", {})
            # 异环计划按北京时间凌晨五点切日，上游按本地零点判星期。
            # 周日计划跨到本地周一时，仅转换本次显式覆写，不改变继承值。
            if (
                now.astimezone(_utils_constants.UTC3).weekday() == 6
                and now.weekday() == 0
                and weekly.get("每周开始运行日") is not None
            ):
                patch = {
                    **patch,
                    "anomaly_pilgrimage": {**weekly, "每周开始运行日": "周一"},
                }
        if name_key == DAILY_ROUTINE_TASK_FILE.casefold() and "Routine Items" in patch:
            base = (
                json.loads(target.read_text(encoding="utf-8-sig"))
                if target.is_file()
                else DEFAULT_CONFIG_DATA[DAILY_ROUTINE_TASK_FILE]
            )
            overrides = {
                item["id"]: item
                for item in patch["Routine Items"]
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            items = []
            for item in base.get("Routine Items", []):
                item_id = item.get("id") if isinstance(item, dict) else None
                if isinstance(item_id, str) and item_id in overrides:
                    override = overrides.pop(item_id)
                    # 保留原日常项上的扩展属性，仅覆写计划显式指定的字段
                    items.append({**item, **override})
                else:
                    items.append(dict(item) if isinstance(item, dict) else item)
            patch = {**patch, "Routine Items": [*items, *overrides.values()]}
        update_oknte_config_data(target, patch)
