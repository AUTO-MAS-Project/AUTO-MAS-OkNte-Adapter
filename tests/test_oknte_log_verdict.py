import asyncio
import re
import uuid
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from app.core import Notify
from app.models.task import LogRecord
from app.task.history_core import TaskHistorySession
from app.utils import process

from auto_mas_oknte_adapter import auto_proxy as proxy_module
from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask
from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
from auto_mas_oknte_adapter.expander import OkNteExpander
from tests.support import activate_config, build_worker, create_runtime_tree


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("detail", "status"),
    [
        ("Resolution Error; ERROR:42", "OK-NTE 游戏分辨率不符合要求"),
        ("ERROR:42", "OK-NTE：ERROR:42"),
        ("DailyRoutineTask:info_set success []", "OK-NTE 日常任务未完成日常领取"),
        ("DailyRoutineTask:info_set success ['Daily Claim']", "Success!"),
    ],
)
async def test_daily_result_checks_fatal_and_claim_after_configured_sign(
    tmp_path, detail, status
):
    uid = uuid.uuid4()
    _root, script, user = await create_runtime_tree(user_id=str(uid))
    path = tmp_path / "test.log"
    path.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False},
            Script={
                "ScriptPath": path,
                "LogPath": path,
                "ConfigPath": tmp_path,
                "SuccessLog": "END:42",
                "ErrorLogMode": "Regex",
                "ErrorLog": r"ERROR:\d+",
            },
        )
    )
    account = await activate_config(
        OkNteUserConfig(Task={"TaskIndex": "2"}, Notify={"PushLogMode": "关闭"})
    )
    proxy = build_worker(AutoProxyTask, script, user, config, account)
    assert await proxy.check() is None
    await proxy.prepare()
    now = datetime.now().astimezone()
    proxy.cur_user_log = await user.add_log_record(now, LogRecord())
    await proxy.check_log(["END:42\n", detail], now)
    assert proxy.cur_user_log.status == status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("run_limit", "stopped", "attempts"),
    [
        pytest.param(1, True, 1, id="crash"),
        pytest.param(3, True, 3, id="startup-retry"),
        pytest.param(3, False, 1, id="cleanup-unconfirmed"),
    ],
)
async def test_startup_error_is_kept_in_history_without_runtime_logs(
    tmp_path, monkeypatch, run_limit, stopped, attempts
):
    uid = uuid.uuid4()
    _root, script, user = await create_runtime_tree(user_id=str(uid))
    log_path = tmp_path / "app.log"
    log_path.touch()
    program = tmp_path / "ok-nte.exe"
    program.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Run={"RunTimesLimit": run_limit},
            Script={
                "ScriptPath": program,
                "LogPath": log_path,
                "ConfigPath": tmp_path,
            },
        )
    )
    account = await activate_config(
        OkNteUserConfig(Task={"TaskIndex": "2"}, Notify={"PushLogMode": "关闭"})
    )
    proxy = build_worker(AutoProxyTask, script, user, config, account)
    assert await proxy.check() is None
    reason = "OK-NTE 启动器更新至 v1.5.10 失败：下载依赖时读取超时"
    startup = AsyncMock(side_effect=RuntimeError(reason))
    if run_limit == 1:
        await proxy.prepare()
        now = datetime.now().astimezone()
        proxy.cur_user_log = await user.add_log_record(now, LogRecord())
        monkeypatch.setattr(proxy, "main_logic", startup)
    else:
        monkeypatch.setattr(proxy_module.OkNteProcessManager, "open_oknte", startup)
        monkeypatch.setattr(proxy, "set_oknte", AsyncMock())
        monkeypatch.setattr(proxy, "run_user_scripts_before", AsyncMock())
        real_sleep = asyncio.sleep

        async def skip_retry_wait(delay, *args, **kwargs):
            if delay != 10:
                return await real_sleep(delay, *args, **kwargs)

        monkeypatch.setattr(asyncio, "sleep", skip_retry_wait)

    worker = tmp_path / "data/apps/ok-nte/working/ok-nte.exe"

    async def stop_process(exe, *, all_sessions=False):
        return stopped or exe != worker

    monkeypatch.setattr(proxy_module.OkNteProcessManager, "kill", AsyncMock())
    monkeypatch.setattr(process, "kill_process", AsyncMock(side_effect=stop_process))
    monkeypatch.setattr(
        process, "is_process_stopped", AsyncMock(side_effect=stop_process)
    )
    monkeypatch.setattr(proxy, "run_user_scripts_after", AsyncMock())
    monkeypatch.setattr(Notify, "send_notice", AsyncMock())
    monkeypatch.setattr(Notify, "push_statistics_report", AsyncMock())
    proxy.history = TaskHistorySession(proxy.task_info)
    save_history = AsyncMock()
    monkeypatch.setattr(proxy.history, "save_user_history", save_history)

    await proxy.run()

    records = save_history.await_args.args[0]
    assert len(records) == attempts
    assert startup.await_count == attempts
    if not stopped:
        assert "无法确认旧 OK-NTE 进程已退出" in records[0].logs
        assert user.status == "异常"
    for record in records:
        assert record.status == "error"
        assert reason in record.message
        assert reason in record.logs
    assert reason in user.result


@pytest.mark.parametrize("mode", ["汇总", "逐条"])
async def test_final_report_keeps_real_failures_and_reconciles_stamina(
    tmp_path, monkeypatch, mode
):
    log_path = tmp_path / "ok-script.log"
    log_path.write_text("任务失败: 上一账号\n", encoding="utf-8")
    program = tmp_path / "ok-nte.exe"
    program.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False, "CloseOnFinish": False},
            Script={
                "ScriptPath": program,
                "LogPath": log_path,
                "ConfigPath": tmp_path / "configs",
                "SuccessLog": "END:42",
            },
        )
    )
    uid = config.users.add(OkNteUserConfig, payload={"Notify": {"PushLogMode": mode}})
    await config.users.commit()
    root, script, user = await create_runtime_tree(
        script_id=str(uuid.uuid4()), user_id=str(uid)
    )
    expander = OkNteExpander(script, config)
    expander.history = TaskHistorySession(root)

    lines = [
        "DailyRoutineTask:开始任务: 日常领取\n",
        "无法找到活跃度奖励领取框\n",
        "DailyRoutineTask:任务失败: 日常领取\n",
        "DailyRoutineTask:任务完成: 周本\n",
        "DailyRoutineTask:任务失败: 委托\n",
        "DailyRoutineTask:info_set skipped ['清扫']\n",
        "当前体力 240\n",
        "双倍次数: 1, 单倍次数: 1\n",
        "当前体力 120\n",
        "共计消耗体力: 60\n",
        "END:42\n",
    ]

    async def run_native_fixture(worker):
        with log_path.open("a", encoding="utf-8") as stream:
            stream.writelines(lines)
        now = datetime.now().astimezone()
        worker.cur_user_log = await user.add_log_record(now, LogRecord())
        await worker.check_log(lines, now)

    monkeypatch.setattr(AutoProxyTask, "main_logic", run_native_fixture)
    monkeypatch.setattr(proxy_module.OkNteProcessManager, "kill", AsyncMock())
    monkeypatch.setattr(process, "kill_process", AsyncMock(return_value=True))
    monkeypatch.setattr(process, "is_process_stopped", AsyncMock(return_value=True))
    monkeypatch.setattr(
        expander.history, "begin_user_history_capture", lambda *a, **k: None
    )
    monkeypatch.setattr(expander.history, "save_user_history", AsyncMock())
    monkeypatch.setattr(Notify, "push_statistics_report", AsyncMock())
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())

    await expander.run()

    assert expander.error is None
    assert user.status == "异常"
    assert "上一账号" not in script.log
    if mode == "汇总":
        assert script.log.splitlines()[-4:] == [
            "✅ 成功: 周本",
            "⏭ 跳过: 日常领取（当日已领取）, 清扫",
            "❌ 失败: 委托",
            "⚡ 剩余体力: 60",
        ]
    else:
        details = script.log.splitlines()[-5:]
        assert all(re.match(r"\d{2}:\d{2} - ", line) for line in details)
        assert [line.split(" - ", 1)[1] for line in details] == [
            "⏭ 跳过: 日常领取（当日已领取）",
            "✅ 成功: 周本",
            "❌ 失败: 委托",
            "⏭ 跳过: 清扫",
            "⚡ 剩余体力: 60",
        ]
