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

"""OK-NTE 原生 GUI 配置会话与只读查看会话（ScriptConfigWorker / ScriptViewWorker）。"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from auto_mas_core import ScriptConfigWorker, ScriptViewWorker, TaskMode
from auto_mas_core.host.core import Publisher
from auto_mas_core.host.core_ws import protocol
from auto_mas_core.host.models_schema import WSTaskNoticeData
from auto_mas_core.host.task_proxy_helpers import (
    CONFIG_BASE_NATIVE,
    CONFIG_BASE_SHARED,
    read_config_base,
    user_uses_quick_config,
)
from auto_mas_core.host.utils import get_logger, process
from auto_mas_core.host.utils import io as _utils_io

from .config import OkNteConfig, OkNteUserConfig
from .config_sync import prepare_config_directory
from .plugin_configs import discover_plugin_configs
from .tools.backup_archive import (
    archive_mas_runtime_backup,
    ensure_quick_config_dir,
    mas_config_dir,
    quick_config_dir,
)
from .tools.native_config import publish_staged_config
from .tools.runtime import OkNteProcessManager, runtime_dir

logger = get_logger("OK-NTE 脚本设置")


class OkNteSessionMixin:
    """OK-NTE 原生 GUI 会话生命周期（配置编辑与只读查看共用）。"""

    def __init__(self, expander, user, config: OkNteUserConfig | None, *, device=None):
        super().__init__(expander, user, config, device=device)
        self.script_config: OkNteConfig = expander.script_config
        self.cur_user_item = user
        self.cur_user_config = config
        self.cur_user_uid = (
            "Default"
            if user.info.user_id in ("default", "Default")
            else user.info.user_id
        )
        self.view_only = self.mode == TaskMode.SCRIPT_VIEW
        self._gui_started = False
        self.crashed = False
        self.native_config_saved = False
        self.oknte_process_manager = OkNteProcessManager(self.script_config)
        self.wait_event: asyncio.Event = asyncio.Event()
        self.script_root_path: Path | None = self.script_config.Info.RootPath
        self.script_exe_path: Path | None = self.script_config.Script.ScriptPath
        self.script_config_path: Path | None = self.script_config.Script.ConfigPath

        script_id = self.script_info.info.script_id
        self.mas_config_dir: Path | None = mas_config_dir(script_id, self.cur_user_uid)
        if self.cur_user_uid != "Default" and config is not None:
            if self.view_only:
                # 账号级只读预览绝不触发同步/迁移，避免把历史备份改写为当前插件结构
                qdir = quick_config_dir(script_id, self.cur_user_uid)
                self.mas_config_dir = (
                    qdir
                    if qdir.is_dir() and any(qdir.iterdir())
                    else mas_config_dir(script_id, self.cur_user_uid)
                )
            elif user_uses_quick_config(config):
                self.mas_config_dir = ensure_quick_config_dir(
                    script_id, self.cur_user_uid, self.script_config
                )
            elif read_config_base(config) == CONFIG_BASE_NATIVE:
                self.mas_config_dir = None
            elif read_config_base(config) == CONFIG_BASE_SHARED:
                self.mas_config_dir = mas_config_dir(script_id, "Default")

    async def check(self) -> str | None:
        if not self.script_root_path or not self.script_root_path.is_dir():
            return "请设置 OK-NTE 脚本路径"
        if not self.script_exe_path or not self.script_exe_path.is_file():
            return "请设置 OK-NTE 脚本路径"
        if self.script_config_path is None:
            return "请设置 OK-NTE 配置路径"
        return None

    async def prepare(self) -> None:
        self.oknte_process_manager = OkNteProcessManager(self.script_config)
        self.wait_event = asyncio.Event()

    async def main_logic(self) -> None:
        assert self.script_exe_path is not None
        await self.set_oknte()
        logger.info(f"启动 OK-NTE GUI 配置进程: {self.script_exe_path}")
        self.wait_event.clear()
        await self.oknte_process_manager.open_oknte(
            self.script_exe_path, use_custom_target=False, require_runtime=True
        )
        self._gui_started = True
        await self.wait_event.wait()

    async def set_oknte(self) -> None:
        assert self.script_config_path is not None and self.script_root_path is not None
        script_id = self.script_info.info.script_id
        logger.info(f"开始配置 OK-NTE GUI: 设置账号 {self.cur_user_uid}")
        await self._kill_oknte_process()
        if not await self.oknte_process_manager.confirm_stopped(all_sessions=True):
            raise RuntimeError("无法确认旧 OK-NTE 进程已退出，已停止下发配置")

        archive_mas_runtime_backup(script_id, self.cur_user_uid)

        if self.view_only and self.cur_user_uid == "Default":
            logger.info("OK-NTE 查看会话跳过配置下发: 原生目录即所选备份")
            return

        if (
            self.mas_config_dir is None
            or not self.mas_config_dir.exists()
            or not any(self.mas_config_dir.iterdir())
        ):
            logger.info("未找到账号级 OK-NTE 配置，使用脚本当前配置启动 GUI")
            return

        live = self.script_config_path
        folder_mode = self.script_config.Script.ConfigPathMode == "Folder"
        snapshot = Path.cwd() / "data" / script_id / "Temp"
        source = self.mas_config_dir if folder_mode else self.mas_config_dir / live.name
        if folder_mode or source.is_file():
            live.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(
                prefix=".oknte-config-", dir=live.parent
            ) as staging:
                staged = Path(staging) if folder_mode else Path(staging) / live.name
                if folder_mode:
                    if self.view_only:
                        shutil.copytree(source, staged, dirs_exist_ok=True)
                    else:
                        native_baseline = (
                            snapshot
                            if snapshot.is_dir() and any(snapshot.iterdir())
                            else (live if live.is_dir() else None)
                        )
                        catalog = discover_plugin_configs(
                            runtime_root=runtime_dir(self.script_root_path),
                            native_config_dir=native_baseline,
                            existing_quick_dir=source,
                        )
                        prepare_config_directory(
                            native_baseline=native_baseline,
                            base_dir=source,
                            quick_dir=None,
                            catalog=catalog,
                            destination=staged,
                        )
                else:
                    shutil.copyfile(source, staged)
                publish_staged_config(
                    staged,
                    live,
                    snapshot,
                    script_id=script_id,
                    folder_mode=folder_mode,
                )

        logger.success(f"OK-NTE GUI 配置已加载: {self.cur_user_uid}")

    async def finish(self) -> None:
        await self._kill_oknte_process()
        if not self._gui_started or self.crashed or self.cur_user_item.status == "异常":
            return
        if not await self.oknte_process_manager.confirm_stopped(all_sessions=True):
            raise RuntimeError("无法确认本次 OK-NTE GUI 已退出，已停止回写配置")

        if self.view_only:
            logger.success("OK-NTE 查看结束（只读，不回写配置）")
            await self.cur_user_item.set_state(status="完成")
            return

        if self.mas_config_dir is None:
            self.native_config_saved = True
            await self.cur_user_item.set_state(status="完成")
            return

        assert self.script_config_path is not None
        self.mas_config_dir.parent.mkdir(parents=True, exist_ok=True)
        if self.script_config.Script.ConfigPathMode == "Folder":
            if not self.script_config_path.exists():
                raise FileNotFoundError(
                    "未找到 OK-NTE 配置目录，请在 GUI 中保存后再点击保存配置"
                )
            _utils_io.swap_in_dir(self.script_config_path, self.mas_config_dir)
            logger.success(f"OK-NTE 配置已保存到: {self.mas_config_dir}")
        elif self.script_config.Script.ConfigPathMode == "File":
            if not self.script_config_path.exists():
                raise FileNotFoundError(
                    "未找到 OK-NTE 配置文件，请在 GUI 中保存后再点击保存配置"
                )
            self.mas_config_dir.mkdir(parents=True, exist_ok=True)
            tmp_file = self.mas_config_dir / (self.script_config_path.name + ".tmp")
            shutil.copy(self.script_config_path, tmp_file)
            tmp_file.replace(self.mas_config_dir / self.script_config_path.name)
            logger.success(
                f"OK-NTE 配置已保存到: {self.mas_config_dir / self.script_config_path.name}"
            )

        await self.cur_user_item.set_state(status="完成")

    async def on_crash(self, exc: BaseException) -> None:
        self.crashed = True
        await self._kill_oknte_process()
        await self.cur_user_item.set_state(status="异常")
        logger.opt(exception=True).warning(f"OK-NTE 脚本设置任务出现异常: {exc}")
        await Publisher.send(
            id=str(self.task_info.uid),
            type=protocol.TASK_NOTICE,
            data=WSTaskNoticeData(
                sourceScriptType="OkNte",
                level="error",
                message=f"OK-NTE 脚本设置任务出现异常: {exc}",
            ),
        )

    async def _kill_oknte_process(self) -> None:
        try:
            await self.oknte_process_manager.kill()
        except Exception as exc:
            logger.opt(exception=True).warning(
                f"通过进程管理器中止 OK-NTE GUI 进程失败: {exc}"
            )
        for exe in self.oknte_process_manager.cleanup_executables():
            try:
                if not await process.kill_process(exe):
                    logger.warning(f"未能完整清理 OK-NTE 进程，将复核退出状态: {exe}")
            except Exception as exc:
                logger.opt(exception=True).warning(
                    f"中止 OK-NTE 进程失败: {exe} ({exc})"
                )


class ScriptConfigTask(OkNteSessionMixin, ScriptConfigWorker):
    """在 OK-NTE 原生 GUI 编辑配置，结束后回写 MAS 配置目录。"""


class ScriptViewTask(OkNteSessionMixin, ScriptViewWorker):
    """只读查看 OK-NTE 备份配置，结束时丢弃 GUI 内改动。"""
