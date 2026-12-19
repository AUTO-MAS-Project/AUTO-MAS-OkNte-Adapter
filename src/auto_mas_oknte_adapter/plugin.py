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

"""OK-NTE 专项插件声明：托管、账号、计划表、执行模式与 HTTP 路由聚合。"""

from __future__ import annotations

from auto_mas_core import (
    Config,
    ExecutionSessionCheckReason,
    ScriptAdapterPlugin,
    ScriptEntry,
    ScriptTypeDecl,
    TaskMode,
)
from auto_mas_core.adapters.script import ExecutionSessionCheckContext
from fastapi import APIRouter

from .api import router as oknte_router
from .config import OkNteConfig, OkNtePlanConfig, OkNteUserConfig
from .expander import OkNteExpander
from .panel_api import PLUGIN_ID
from .panel_api import router as panel_router
from .tools.restore_service import RESTORE_POOLS

router = APIRouter()
router.include_router(oknte_router, prefix=f"/api/plugin/{PLUGIN_ID}", tags=["OKNTE"])
router.include_router(
    panel_router, prefix=f"/api/plugin/{PLUGIN_ID}", include_in_schema=False
)


def execution_session_check(
    config: ScriptEntry, context: ExecutionSessionCheckContext
) -> ExecutionSessionCheckReason | None:
    """OK-NTE PC 客户端支持在非主执行会话内运行。"""
    _ = context
    if not isinstance(config, OkNteConfig):
        return "unsupported_config"
    return None


class Plugin(ScriptAdapterPlugin):
    """OK-NTE 专项插件入口。"""

    wants = ("obs.save_replay",)
    script_type_key = "OkNte"
    api_router = router
    decl = ScriptTypeDecl(
        script_type=OkNteConfig,
        user_type=OkNteUserConfig,
        expander_class=OkNteExpander,
        plan_type=OkNtePlanConfig,
        supported_modes=(
            TaskMode.AUTO_PROXY,
            TaskMode.SCRIPT_CONFIG,
            TaskMode.SCRIPT_VIEW,
        ),
        restore_pools=tuple(RESTORE_POOLS),
        execution_session_check=execution_session_check,
        activity_game="nte",
    )

    async def pre_enable(self) -> None:
        """在配置激活前接入宿主引用集合，并避免与内置 OkNte 重名并存。"""
        builtin = Config.ScriptConfig.entry_types.get("OkNteConfig")
        if builtin is not None and builtin.__module__.startswith("app."):
            raise RuntimeError(
                "当前 AUTO-MAS 仍内置 OkNte 专项，请更新至已迁移 OkNte 的宿主"
            )
        refs = {"PlanConfig": Config.PlanConfig, "games": Config.GameConfig}
        OkNteConfig.related_config = refs
        OkNteUserConfig.related_config = refs

    async def on_disable(self) -> None:
        """卸载本插件时释放对宿主引用表的绑定。"""
        OkNteConfig.related_config = {}
        OkNteUserConfig.related_config = {}
