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

"""OK-NTE 托管级展开器：管理原生配置快照、计划表读锁、逐账号派发与收尾报告。"""

from __future__ import annotations

import shutil
import uuid
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from typing import TYPE_CHECKING

from auto_mas_core import ModeWorker, TaskMode, UserExpander
from auto_mas_core.host import core_notify_report as _node_report
from auto_mas_core.host.config import ConfigCollection, config_manager
from auto_mas_core.host.core import Config, Notify, Publisher
from auto_mas_core.host.core_notify_task_content import push_maintenance_notice
from auto_mas_core.host.models_notification_report import (
    TaskResultReport,
    UserReportText,
)
from auto_mas_core.host.models_schema import WSTaskNoticeData
from auto_mas_core.host.models_task import TaskUserItem
from auto_mas_core.host.task_client import ClientProcess
from auto_mas_core.host.task_proxy_helpers import (
    user_uses_native_base,
    user_uses_quick_config,
)
from auto_mas_core.host.utils import LOG_TYPE_ERROR, TASK_MODE_ZH, get_logger, log_box
from auto_mas_core.host.utils import io as _utils_io

from .config import OkNteConfig, OkNtePlanConfig, OkNteUserConfig
from .config_session import ScriptConfigTask, ScriptViewTask
from .tools.backup_archive import archive_native_backup
from .tools.native_config import config_file_fingerprint
from .tools.runtime import OkNteProcessManager

if TYPE_CHECKING:
    from .auto_proxy import AutoProxyTask

logger = get_logger("OK-NTE 调度器")

_SUPPORTED_MODES = (
    TaskMode.AUTO_PROXY,
    TaskMode.SCRIPT_CONFIG,
    TaskMode.SCRIPT_VIEW,
)


class OkNteExpander(UserExpander[OkNteConfig]):
    """OK-NTE 控制器（ok-script 线，L3 展开器）。"""

    maintenance_message = "异环正在维护"

    def __init__(self, script, config: OkNteConfig, *, device=None):
        super().__init__(script, config, device=device)
        self.user_config: ConfigCollection[OkNteUserConfig] = config.users
        self.begin_time = ""
        self.temp_path: Path | None = None
        self.script_config_path: Path | None = None
        self.game_manager: ClientProcess | None = None
        self.had_original_script_config = False
        self._prepared = False
        self._snapshot_prepared = False
        self._config_handoff_blocked = False
        self.plan_locks: list[tuple[OkNtePlanConfig, object]] = []
        self._active_config_task: ScriptConfigTask | ScriptViewTask | None = None
        self._proxy_tasks: dict[uuid.UUID, AutoProxyTask] = {}

    def can_run_user(self, entry) -> bool:
        return super().can_run_user(entry) and (
            self.task_info.mode != TaskMode.AUTO_PROXY
            or not isinstance(entry, OkNteUserConfig)
            or entry.Info.RemainedDay != 0
        )

    async def check(self) -> str | None:
        if self.task_info.mode not in _SUPPORTED_MODES:
            return "不支持的任务模式, 请检查任务配置！"
        if not isinstance(self.script_config, OkNteConfig):
            return "托管配置类型错误, 不是 OK-NTE 类型"
        if self.task_info.mode in (TaskMode.SCRIPT_CONFIG, TaskMode.SCRIPT_VIEW):
            if (
                not self.script_config.Info.RootPath
                or not self.script_config.Info.RootPath.is_dir()
            ):
                return "请设置 OK-NTE 脚本路径"
            if (
                not self.script_config.Script.ScriptPath
                or not self.script_config.Script.ScriptPath.is_file()
            ):
                return "请设置 OK-NTE 脚本路径"
            if not str(self.script_config.Script.ConfigPath or "").strip():
                return "请设置 OK-NTE 配置路径"
        return None

    async def prepare(self) -> None:
        self.begin_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        script_config = self.script_config
        script_id = self.script_info.info.script_id

        if self.task_info.mode == TaskMode.AUTO_PROXY:
            plan_ids = set()
            for user in self.script_info.users.values():
                entry = self.resolve_user(user)
                if (
                    isinstance(entry, OkNteUserConfig)
                    and self.can_run_user(entry)
                    and entry.Info.PlanMode != "Fixed"
                ):
                    plan_ids.add(entry.Info.PlanMode)
            for plan_id in plan_ids:
                plan = Config.PlanConfig[plan_id]
                if not isinstance(plan, OkNtePlanConfig):
                    raise ValueError("所选计划不是 OkNte 计划表")
                self.plan_locks.append((plan, await plan.lock_s()))

        self.game_manager = None
        if script_config.Game.Enabled and (
            script_config.Game.LaunchBeforeTask or script_config.Game.CloseOnFinish
        ):
            self.game_manager = ClientProcess(device=self.device)

        script_config_path = script_config.Script.ConfigPath
        if script_config_path is None:
            raise ValueError("ConfigPath未配置，请检查路径设置")
        self.script_config_path = script_config_path
        self.temp_path = Path.cwd() / f"data/{script_id}/Temp"
        await self._recover_previous_run()
        if self.script_config_path.exists():
            self.had_original_script_config = True
            if script_config.Script.ConfigPathMode == "Folder":
                _utils_io.commit_native_config_snapshot(
                    self.temp_path,
                    self.script_config_path,
                    script_id=script_id,
                )
            elif script_config.Script.ConfigPathMode == "File":
                self.temp_path.mkdir(parents=True, exist_ok=True)
                backup_file = self.temp_path / "config.temp"
                shutil.copy(self.script_config_path, backup_file)
                _utils_io.write_native_config_snapshot(
                    self.temp_path,
                    script_id=script_id,
                    original_exists=True,
                    baseline=config_file_fingerprint(backup_file),
                )
        else:
            self.temp_path.mkdir(parents=True, exist_ok=True)
            _utils_io.write_native_config_snapshot(
                self.temp_path,
                script_id=script_id,
                original_exists=False,
                baseline="",
            )
        self._snapshot_prepared = True

        with suppress(Exception):
            archive_native_backup(
                self.script_config_path, script_config.Script.ConfigPathMode
            )
        self._prepared = True

    def build_worker(
        self, user: TaskUserItem, config: OkNteUserConfig | None, *, device=None
    ) -> ModeWorker:
        mode = self.task_info.mode
        if mode == TaskMode.AUTO_PROXY:
            # 执行账号时才加载 OCR 和原生窗口依赖，插件导入不提前初始化它们。
            from .auto_proxy import AutoProxyTask

            return AutoProxyTask(self, user, config, device=device)
        if mode == TaskMode.SCRIPT_CONFIG:
            return ScriptConfigTask(self, user, config, device=device)
        if mode == TaskMode.SCRIPT_VIEW:
            return ScriptViewTask(self, user, config, device=device)
        raise ValueError(f"不支持的任务模式: {mode}")

    async def spawn(self, child: ModeWorker) -> None:
        if isinstance(child, (ScriptConfigTask, ScriptViewTask)):
            self._active_config_task = child
        try:
            await super().spawn(child)
        finally:
            if self.task_info.mode == TaskMode.AUTO_PROXY:
                self._proxy_tasks[child.user_info.uid] = child
        if (
            self.task_info.mode == TaskMode.AUTO_PROXY
            and not await self._confirm_script_stopped(self.script_config)
        ):
            self._config_handoff_blocked = True
            message = "无法确认旧 OK-NTE 进程已退出，已停止处理后续账号"
            logger.warning(message)
            await self.script_info.append_log(f"\n{message}")
            raise RuntimeError(message)

    async def _confirm_script_stopped(self, config: OkNteConfig) -> bool:
        try:
            return await OkNteProcessManager(config).confirm_stopped(all_sessions=True)
        except (OSError, ValueError) as exc:
            logger.opt(exception=True).warning(f"无法复核 OK-NTE 进程状态: {exc}")
            return False

    async def _recover_previous_run(self) -> None:
        if self.temp_path is None or not self.temp_path.exists():
            return
        if self.script_config_path is None:
            raise RuntimeError("OK-NTE 配置快照路径未初始化")
        if not await self._confirm_script_stopped(self.script_config):
            raise RuntimeError("无法确认旧 OK-NTE 进程已退出，已保留原配置快照")
        self._recover_config_snapshot(
            self.temp_path,
            self.script_config_path,
            file_mode=self.script_config.Script.ConfigPathMode == "File",
        )

    def _recover_config_snapshot(
        self, snapshot_path: Path, live_path: Path, *, file_mode: bool
    ) -> None:
        script_id = self.script_info.info.script_id
        if file_mode:
            file_snapshot = snapshot_path / "config.temp"
            snapshot = _utils_io.read_native_config_snapshot(
                snapshot_path, expected_script_id=script_id
            )
            if (
                snapshot is not None
                and snapshot.fingerprint_version
                == _utils_io.NATIVE_CONFIG_FINGERPRINT_VERSION
                and (not snapshot.original_exists or file_snapshot.is_file())
            ):
                fingerprint = (
                    config_file_fingerprint(live_path) if live_path.is_file() else None
                )
                if not live_path.exists() or (
                    fingerprint is not None and snapshot.matches_injected(fingerprint)
                ):
                    if snapshot.original_exists:
                        _utils_io.atomic_write(live_path, file_snapshot.read_bytes())
                    elif fingerprint is not None:
                        live_path.unlink()
                    _utils_io.clear_native_config_snapshot(snapshot_path)
                    return
                if fingerprint == snapshot.baseline:
                    _utils_io.clear_native_config_snapshot(snapshot_path)
                    return
            if file_snapshot.is_file():
                backup_dir = Path(
                    mkdtemp(prefix="Temp.unresolved.", dir=snapshot_path.parent)
                )
                shutil.copy2(file_snapshot, backup_dir / file_snapshot.name)
                logger.warning(f"已保留 OK-NTE 原配置文件备份供手动恢复: {backup_dir}")
            _utils_io.clear_native_config_snapshot(snapshot_path)
            return

        result = _utils_io.recover_native_config(
            snapshot_path,
            live_path,
            expected_script_id=script_id,
            preserve_on_mismatch=True,
        )
        if result == "restored":
            logger.info("已恢复上次中断前的 OK-NTE 原始配置")
        elif result == "legacy":
            logger.warning(
                "检测到上次中断残留的 OK-NTE 原生配置快照由旧版本生成, 已改名保留以便手动恢复"
            )
        elif result == "skipped":
            logger.warning(
                "检测到 OK-NTE 原生配置在中断后被改动，已保留当前配置和旧快照"
            )

    def _keep_script_config_changes(self) -> bool:
        task = self._active_config_task
        if task is None or task.view_only:
            return False
        if task.native_config_saved:
            return True
        if task.cur_user_config is not None:
            return user_uses_native_base(
                task.cur_user_config
            ) and not user_uses_quick_config(task.cur_user_config)
        return False

    async def _restore_script_config_from_temp(self) -> None:
        if not (
            self._snapshot_prepared
            and self.temp_path
            and self.temp_path.exists()
            and self.script_config_path
        ):
            return
        if not await self._confirm_script_stopped(self.script_config):
            self._config_handoff_blocked = True
            message = "无法确认旧 OK-NTE 进程已退出，已保留原配置快照"
            logger.warning(message)
            await self.script_info.append_log(f"\n{message}")
            return
        try:
            if self._keep_script_config_changes():
                _utils_io.clear_native_config_snapshot(self.temp_path)
                return
            file_mode = self.script_config.Script.ConfigPathMode == "File"
            if not self.had_original_script_config:
                self._recover_config_snapshot(
                    self.temp_path, self.script_config_path, file_mode=file_mode
                )
                return
            if file_mode:
                file_snapshot = self.temp_path / "config.temp"
                shutil.copy(file_snapshot, self.script_config_path)
            else:
                _utils_io.swap_in_dir(self.temp_path, self.script_config_path)
        except Exception as exc:
            logger.opt(exception=True).warning(f"复原 OK-NTE 脚本配置失败: {exc}")
            await self.script_info.append_log(
                "\n恢复 OK-NTE 原配置失败，已保留配置快照"
            )
            self._config_handoff_blocked = True
        else:
            _utils_io.clear_native_config_snapshot(self.temp_path)

    @property
    def all_users_maintenance_skipped(self) -> bool:
        users = list(self.script_info.users.values())
        return bool(users) and all(
            user.status == "跳过"
            and (worker := self._proxy_tasks.get(user.uid)) is not None
            and worker.maintenance_skipped
            for user in users
        )

    async def finish(self) -> None:
        try:
            await self._restore_script_config_from_temp()
            if self.task_info.mode == TaskMode.AUTO_PROXY:
                await config_manager.flush()
                users = list(self.script_info.users.values())
                if (
                    self._prepared
                    and users
                    and (
                        self._proxy_tasks
                        or any(
                            user.status in ("完成", "跳过", "异常") for user in users
                        )
                    )
                ):
                    await self._push_proxy_report()
        finally:
            for plan, ticket in reversed(self.plan_locks):
                await plan.unlock(ticket)
            self.plan_locks.clear()

    async def final_task(self) -> None:
        await super().final_task()
        if self._config_handoff_blocked:
            await self.script_info.set_state(status="异常")
        elif (
            self.all_users_maintenance_skipped
            and not self.cancelled
            and self.error is None
        ):
            await self.script_info.set_state(status="跳过")

    async def _push_proxy_report(self) -> None:
        users = list(self.script_info.users.values())
        completed = sum(1 for u in users if u.status == "完成")
        skipped = sum(1 for u in users if u.status == "跳过")
        uncompleted = len(users) - completed - skipped
        has_uncompleted = uncompleted > 0
        user_result_text = self._render_user_results(has_uncompleted=has_uncompleted)
        if user_result_text:
            await self.script_info.set_log(
                f"{self.script_info.log}\n{user_result_text}"
                if self.script_info.log
                else user_result_text
            )
        mode_zh = TASK_MODE_ZH.get(self.task_info.mode.value, "自动代理")
        title = (
            f"{datetime.now().strftime('%m-%d')} | "
            f"{self.script_info.name or '空白'}的{mode_zh}任务报告"
        )
        end_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            if self.all_users_maintenance_skipped:
                await push_maintenance_notice(
                    message=self.maintenance_message, task_info=self.task_info
                )
            else:
                report = TaskResultReport.from_message(
                    {
                        "title": f"{mode_zh}任务报告",
                        "script_name": self.script_info.name or "空白",
                        "start_time": self.begin_time,
                        "end_time": end_time,
                        "completed_count": completed,
                        "uncompleted_count": uncompleted,
                        "result": user_result_text or self.script_info.result,
                    }
                )
                await Notify.push_proxy_result(
                    title=title,
                    report=report,
                    task_info=self.task_info,
                )
        except Exception as exc:
            logger.opt(exception=True).warning(f"推送代理结果时出现异常: {exc}")
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(
                    sourceScriptType="OkNte",
                    level="error",
                    message=f"推送代理结果时出现异常: {exc}",
                ),
            )

    def _render_user_results(self, *, has_uncompleted: bool) -> str:
        report_rows = []
        for user in self.script_info.users.values():
            worker = self._proxy_tasks.get(user.uid)
            raw_entries = worker.push_log if worker is not None else []
            mode = worker.push_log_mode if worker is not None else "汇总"
            entries = [
                item
                if isinstance(item, log_box.LogEntry)
                else log_box.LogEntry.from_legacy(item)
                for item in raw_entries
                if (item.log_type if isinstance(item, log_box.LogEntry) else item[0])
                != LOG_TYPE_ERROR
                or has_uncompleted
            ]
            if mode == "关闭":
                details = []
            elif mode == "汇总":
                details = _node_report.render_aggregate_push_log(entries)
            else:
                details = _node_report.render_scatter_push_log(entries)
            detail_lines = tuple(details)
            user.set_completion_details(detail_lines)
            report_rows.append(
                UserReportText(
                    name=user.name,
                    result=user.result,
                    detail_lines=detail_lines,
                )
            )
        return _node_report.render_user_result_text(report_rows)
