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

"""OK-NTE 三页整页原生面板私有接口，统一执行宿主头部鉴权与目标校验。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from auto_mas_core import Config, Plugin
from auto_mas_core.host.config_errors import DeletedNodeError
from auto_mas_core.host.utils_common import constants as _utils_constants
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import api_service as oknte_api
from .config import (
    ROTATION_DAYS,
    WEEKDAYS,
    OkNteConfig,
    OkNtePlanConfig,
    OkNteUserConfig,
)

PLUGIN_ID = "oknte_adapter"
router = APIRouter()


def _error(
    status_code: int, message: str, *, updated_files: list[str] | None = None
) -> HTTPException:
    detail: dict[str, Any] = {"code": status_code, "message": message}
    if updated_files is not None:
        detail["updatedFiles"] = updated_files
    return HTTPException(status_code=status_code, detail=detail)


def _authorize(request: Request, entry: Any, page: str) -> None:
    if (
        request.headers.get("x-plugin-ui-provider") != PLUGIN_ID
        or request.headers.get("x-plugin-ui-page") != page
    ):
        raise _error(403, "面板与配置类型不匹配")
    mount = Plugin.resolve_frontend_surfaces(entry).get(page)
    if mount is None or mount.activationId != request.headers.get(
        "x-plugin-ui-activation"
    ):
        raise _error(409, "插件界面已失效，请重新打开")


def _script(script_id: UUID) -> OkNteConfig:
    script = Config.ScriptConfig.get(script_id)
    if not isinstance(script, OkNteConfig):
        raise _error(404, "找不到 OK-NTE 托管")
    return script


async def _script_panel(request: Request, script_id: UUID) -> OkNteConfig:
    script = _script(script_id)
    _authorize(request, script, "script")
    return script


async def _user_panel(
    request: Request, script_id: UUID, user_id: UUID
) -> tuple[OkNteConfig, OkNteUserConfig]:
    script = _script(script_id)
    user = script.users.get(user_id)
    if not isinstance(user, OkNteUserConfig):
        raise _error(404, "找不到 OK-NTE 账号")
    _authorize(request, user, "user")
    return script, user


async def _plan_panel(request: Request, plan_id: UUID) -> OkNtePlanConfig:
    plan = Config.PlanConfig.get(plan_id)
    if not isinstance(plan, OkNtePlanConfig):
        raise _error(404, "找不到 OK-NTE 计划表")
    _authorize(request, plan, "plan")
    return plan


ScriptPanel = Annotated[OkNteConfig, Depends(_script_panel)]
UserPanel = Annotated[tuple[OkNteConfig, OkNteUserConfig], Depends(_user_panel)]
PlanPanel = Annotated[OkNtePlanConfig, Depends(_plan_panel)]


class RootPathPatch(BaseModel):
    rootPath: str = Field(..., min_length=1)


class TaskPreviewIn(BaseModel):
    taskIndex: int = Field(..., ge=1, le=19)
    exitOnFinish: bool = True


class ConfigBatchPut(BaseModel):
    configs: dict[str, dict[str, Any]] = Field(default_factory=dict)


@router.put("/editor/script/{script_id}/root")
async def update_script_root(script: ScriptPanel, body: RootPathPatch):
    if script.is_locked:
        raise _error(409, "OK-NTE 正在运行，请结束任务后编辑")
    try:
        derived = oknte_api.resolve_root_layout(Path(body.rootPath))
        validated_info = OkNteConfig.InfoFields.model_validate(
            {"RootPath": derived["rootPath"]}
        )
        validated_script = OkNteConfig.ScriptFields.model_validate(
            {
                "ScriptPath": derived["scriptPath"],
                "ConfigPath": derived["configPath"],
                "LogPath": derived["logPath"],
                "ConfigPathMode": derived["configPathMode"],
            }
        )
        if (
            validated_info.RootPath is None
            or validated_script.ScriptPath is None
            or validated_script.ConfigPath is None
            or validated_script.LogPath is None
        ):
            raise ValueError(
                "所选根目录或派生路径受安全路径策略限制，不能与 AUTO-MAS 目录重叠"
            )
        await Config.update_script(
            str(script.uid),
            {
                "Info": {"RootPath": str(validated_info.RootPath)},
                "Script": {
                    "ScriptPath": str(validated_script.ScriptPath),
                    "ConfigPath": str(validated_script.ConfigPath),
                    "LogPath": str(validated_script.LogPath),
                    "ConfigPathMode": validated_script.ConfigPathMode,
                },
            },
        )
    except (OSError, ValueError, DeletedNodeError) as exc:
        raise _error(422, str(exc)) from exc
    return {
        "rootPath": str(script.Info.RootPath),
        "scriptPath": str(script.Script.ScriptPath),
        "configPath": str(script.Script.ConfigPath),
        "logPath": str(script.Script.LogPath),
        "configPathMode": script.Script.ConfigPathMode,
    }


@router.post("/editor/user/{script_id}/{user_id}/task-preview")
async def preview_user_task(ctx: UserPanel, body: TaskPreviewIn):
    script, _user = ctx
    try:
        arg = oknte_api.preview_task_argument(str(script.uid), body.taskIndex)
    except (KeyError, DeletedNodeError) as exc:
        raise _error(404, "OK-NTE 托管不存在，请刷新后重试") from exc
    except ValueError as exc:
        raise _error(422, str(exc)) from exc
    argv = ["-t", arg]
    if body.exitOnFinish:
        argv.append("-e")
    return {"taskArgument": arg, "argv": argv}


@router.post("/editor/user/{script_id}/{user_id}/configs/list")
async def list_user_configs(ctx: UserPanel):
    script, user = ctx
    if script.is_locked or user.is_locked:
        raise _error(409, "OK-NTE 正在运行，请结束任务后编辑")
    try:
        files, option_labels, mas_config_dir, warnings = (
            oknte_api.list_configs_with_warnings(str(script.uid), str(user.uid))
        )
    except ValueError as exc:
        raise _error(422, str(exc)) from exc
    except OSError as exc:
        raise _error(500, str(exc)) from exc
    return {
        "files": files,
        "optionLabels": option_labels,
        "configPath": str(mas_config_dir) if mas_config_dir else None,
        "warnings": warnings,
    }


@router.get("/editor/user/{script_id}/{user_id}/plans")
async def list_user_plans(_ctx: UserPanel):
    """账号页计划选择器：只列出本插件的计划表，标签取计划表名称。"""
    return [
        {"value": str(uid), "label": plan.Info.Name}
        for uid, plan in Config.PlanConfig.items()
        if isinstance(plan, OkNtePlanConfig)
    ]


@router.put("/editor/user/{script_id}/{user_id}/configs")
async def save_user_configs(ctx: UserPanel, body: ConfigBatchPut):
    script, user = ctx
    if script.is_locked or user.is_locked:
        raise _error(409, "OK-NTE 正在运行，请结束任务后编辑")
    try:
        updated_files = oknte_api.save_configs(
            str(script.uid), str(user.uid), configs=body.configs
        )
    except oknte_api.PartialConfigSaveError as exc:
        raise _error(500, str(exc), updated_files=exc.updated_files) from exc
    except ValueError as exc:
        raise _error(422, str(exc)) from exc
    except OSError as exc:
        raise _error(500, str(exc)) from exc
    return {"updatedFiles": updated_files}


@router.get("/editor/plan/{plan_id}")
async def get_plan_overview(plan: PlanPanel):
    mode = plan.Info.Mode
    rotate_days = plan.Info.RotateDays
    if mode == "ALL":
        slots = ["ALL"]
    elif mode == "Weekly":
        slots = list(WEEKDAYS)
    else:
        slots = list(ROTATION_DAYS[:rotate_days])
    current_slot = plan.current_group(datetime.now(tz=_utils_constants.UTC3))
    return {
        "mode": mode,
        "rotateDays": rotate_days,
        "slots": slots,
        "currentSlot": current_slot,
    }


@router.get("/editor/plan/{plan_id}/slots/{day}")
async def get_plan_slot(plan: PlanPanel, day: str):
    try:
        files, option_labels, warnings, reference_script_id = (
            oknte_api.plan_slot_detail(str(plan.uid), day)
        )
    except ValueError as exc:
        raise _error(422, str(exc)) from exc
    except (KeyError, OSError) as exc:
        raise _error(500, str(exc)) from exc
    return {
        "day": day,
        "files": files,
        "optionLabels": option_labels,
        "warnings": warnings,
        "referenceScriptId": reference_script_id,
    }


@router.put("/editor/plan/{plan_id}/slots/{day}")
async def put_plan_slot(plan: PlanPanel, day: str, body: ConfigBatchPut):
    if plan.is_locked:
        raise _error(409, "OK-NTE 计划表正在运行，请结束任务后编辑")
    try:
        group, key = oknte_api.plan_configs(
            str(plan.uid), day, body.configs, replace=True
        )
        await Config.update_plan(str(plan.uid), {group: {"Key": key}})
    except ValueError as exc:
        raise _error(422, str(exc)) from exc
    except (KeyError, OSError) as exc:
        raise _error(500, str(exc)) from exc
    return {"day": group, "configs": key["Configs"]}
