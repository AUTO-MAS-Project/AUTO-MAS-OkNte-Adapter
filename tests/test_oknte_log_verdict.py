import asyncio
import json
import re
import uuid
from datetime import datetime, timedelta
from unittest.mock import ANY, AsyncMock, Mock

import pytest
from app.core import Notify, Publisher
from app.core.ws import protocol
from app.models.notification.report import TaskResultReport
from app.models.task import LogRecord
from app.utils import process
from auto_mas_core import History

from auto_mas_oknte_adapter import auto_proxy as proxy_module
from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask
from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
from auto_mas_oknte_adapter.expander import OkNteExpander
from auto_mas_oknte_adapter.push_log import OKNTE_PUSH_RULES, oknte_resolve
from tests.support import activate_config, build_worker, create_runtime_tree


@pytest.fixture
def log_clock(monkeypatch):
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(proxy_module, "_monotonic", clock)
    return clock


@pytest.fixture
async def stall_proxy(tmp_path, monkeypatch):
    _root, script, user = await create_runtime_tree(user_id=str(uuid.uuid4()))
    log_path = tmp_path / "ok-script.log"
    log_path.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False},
            Run={"RunTimeLimit": 1, "RunTimesLimit": 2},
            Script={
                "ScriptPath": log_path,
                "LogPath": log_path,
                "ConfigPath": tmp_path,
                "SuccessLog": "END:42",
            },
        )
    )
    account = await activate_config(
        OkNteUserConfig(Task={"TaskIndex": "1"}, Notify={"PushLogMode": "关闭"})
    )
    proxy = build_worker(AutoProxyTask, script, user, config, account)
    assert await proxy.check() is None
    await proxy.prepare()
    monkeypatch.setattr(
        proxy.oknte_process_manager, "is_running", AsyncMock(return_value=True)
    )
    return proxy


@pytest.fixture
def attempt_proxy(stall_proxy, monkeypatch):
    proxy = stall_proxy
    monkeypatch.setattr(proxy.oknte_process_manager, "open_oknte", AsyncMock())
    monkeypatch.setattr(proxy, "_kill_oknte_process", AsyncMock())
    monkeypatch.setattr(proxy, "kill_managed_process", AsyncMock())
    monkeypatch.setattr(proxy, "set_oknte", AsyncMock())
    monkeypatch.setattr(proxy, "run_user_scripts_before", AsyncMock())
    monkeypatch.setattr(Notify, "send_notice", AsyncMock())
    monkeypatch.setattr(proxy_module.asyncio, "sleep", AsyncMock())
    return proxy


async def test_log_stalls_only_after_timeout_boundary(stall_proxy, log_clock):
    proxy = stall_proxy
    user = proxy.cur_user_item
    latest_time = datetime.now().astimezone()
    proxy.cur_user_log = await user.add_log_record(latest_time, LogRecord())
    lines = ["普通日志\n"]
    limit = proxy.script_config.Run.RunTimeLimit * 60

    for elapsed in (0, limit - 1, limit):
        log_clock.return_value = 100.0 + elapsed
        await proxy.check_log(lines, latest_time)
        assert proxy.cur_user_log.status == "OK-NTE 正常运行中"
        assert not proxy.wait_event.is_set()

    log_clock.return_value += 1
    await proxy.check_log(lines, latest_time)
    assert proxy.cur_user_log.status == "OK-NTE 运行超时"
    assert proxy._log_result_key == "log_timeout"
    assert user.status == "异常"
    assert proxy.wait_event.is_set()


async def test_log_progress_restarts_stall_timer(stall_proxy, log_clock):
    proxy = stall_proxy
    latest_time = datetime.now().astimezone()
    proxy.cur_user_log = await proxy.cur_user_item.add_log_record(
        latest_time, LogRecord()
    )
    limit = proxy.script_config.Run.RunTimeLimit * 60

    await proxy.check_log(["普通日志\n"], latest_time)
    log_clock.return_value += limit - 1
    latest_time += timedelta(seconds=1)
    await proxy.check_log(["更新后的日志\n"], latest_time)
    log_clock.return_value += limit - 1
    await proxy.check_log(["更新后的日志\n"], latest_time)

    assert proxy.cur_user_log.status == "OK-NTE 正常运行中"
    assert not proxy.wait_event.is_set()


async def test_process_exit_takes_priority_over_log_stall(stall_proxy, log_clock):
    proxy = stall_proxy
    user = proxy.cur_user_item
    latest_time = datetime.now().astimezone()
    proxy.cur_user_log = await user.add_log_record(latest_time, LogRecord())
    lines = ["普通日志\n"]
    await proxy.check_log(lines, latest_time)

    log_clock.return_value += proxy.script_config.Run.RunTimeLimit * 60 + 1
    proxy.oknte_process_manager.is_running.return_value = False
    await proxy.check_log(lines, latest_time)

    assert proxy.cur_user_log.status == "OK-NTE 在完成任务前退出"
    assert proxy._log_result_key == "process_exit"
    assert user.status == "异常"
    assert proxy.wait_event.is_set()


async def test_retry_resets_log_stall_and_keeps_terminal_signal(
    attempt_proxy, log_clock, monkeypatch
):
    proxy = attempt_proxy
    latest_time = datetime.now().astimezone()
    lines = ["普通日志\n"]
    limit = proxy.script_config.Run.RunTimeLimit * 60
    second_started = asyncio.Event()

    async def first_attempt(*args):
        await proxy.check_log(lines, latest_time)
        log_clock.return_value += limit + 1
        await proxy.check_log(lines, latest_time)
        assert proxy._log_result_key == "log_timeout"
        assert proxy.wait_event.is_set()

    async def second_attempt(*args):
        first_monitor.stop.assert_awaited_once()
        assert proxy.log_monitor is second_monitor
        assert not proxy.wait_event.is_set()
        second_started.set()

    first_monitor = Mock(start_monitor_file=first_attempt, stop=AsyncMock())
    second_monitor = Mock(start_monitor_file=second_attempt, stop=AsyncMock())
    monitor_factory = Mock(side_effect=[first_monitor, second_monitor])
    monkeypatch.setattr(proxy_module, "LogMonitor", monitor_factory)

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(proxy._run_attempts())
        await second_started.wait()
        await proxy.check_log(lines, latest_time)
        assert proxy.cur_user_log.status == "OK-NTE 正常运行中"
        assert not proxy.wait_event.is_set()
        await proxy.check_log(["END:42\n"], latest_time)

    assert monitor_factory.call_count == 2
    second_monitor.stop.assert_awaited_once()
    assert proxy.run_complete
    assert proxy.cur_user_item.status == "完成"
    assert proxy.cur_user_log.status == "Success!"


@pytest.mark.parametrize(
    ("first_offset", "receive_progress"),
    [
        pytest.param(0, False, id="first-empty-at-limit"),
        pytest.param(1, False, id="first-empty-after-limit"),
        pytest.param(-1, True, id="progress-after-empty"),
    ],
)
async def test_first_empty_callback_uses_monitor_start_time(
    attempt_proxy, log_clock, monkeypatch, first_offset, receive_progress
):
    proxy = attempt_proxy
    proxy.script_config.Run.RunTimesLimit = 1
    await proxy.script_config.commit()
    limit = proxy.script_config.Run.RunTimeLimit * 60
    started = asyncio.Event()

    async def start_monitor(*args):
        started.set()

    monitor = Mock(start_monitor_file=start_monitor, stop=AsyncMock())
    monkeypatch.setattr(proxy_module, "LogMonitor", Mock(return_value=monitor))

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(proxy._run_attempts())
        await started.wait()
        latest_time = proxy.log_start_time
        log_clock.return_value = 100.0 + limit + first_offset
        await proxy.check_log([], latest_time)
        assert proxy.wait_event.is_set() == (first_offset > 0)

        if receive_progress:
            lines = ["普通日志\n"]
            await proxy.check_log(lines, latest_time)
            log_clock.return_value += limit
            await proxy.check_log(lines, latest_time)
            assert not proxy.wait_event.is_set()
            log_clock.return_value += 1
            await proxy.check_log(lines, latest_time)
        elif first_offset == 0:
            log_clock.return_value += 1
            await proxy.check_log([], latest_time)

        assert proxy._log_result_key == "log_timeout"
        assert proxy.wait_event.is_set()

    monitor.stop.assert_awaited_once()


async def test_monitor_stops_when_start_raises(attempt_proxy, monkeypatch):
    monitor = Mock(
        start_monitor_file=AsyncMock(side_effect=RuntimeError("monitor start failed")),
        stop=AsyncMock(),
    )
    monkeypatch.setattr(proxy_module, "LogMonitor", Mock(return_value=monitor))

    with pytest.raises(RuntimeError, match="monitor start failed"):
        await attempt_proxy._run_attempts()

    monitor.stop.assert_awaited_once()


@pytest.mark.parametrize(
    ("terminal_line", "expected_error"),
    [
        pytest.param("END:42\n", asyncio.CancelledError, id="manual-cancel"),
        pytest.param("Resolution Error\n", TimeoutError, id="hard-timeout"),
    ],
)
async def test_outer_cancellation_propagates_during_monitor_stop(
    attempt_proxy, monkeypatch, terminal_line, expected_error
):
    proxy = attempt_proxy
    deadline = asyncio.timeout(None)
    stop_swallowed_cancel = asyncio.Event()

    async def start_monitor(*args):
        await proxy.check_log([terminal_line], proxy.log_start_time)

    async def stop_monitor():
        if expected_error is TimeoutError:
            deadline.reschedule(asyncio.get_running_loop().time())
        else:
            asyncio.current_task().cancel()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stop_swallowed_cancel.set()

    monitor = Mock(
        start_monitor_file=start_monitor, stop=AsyncMock(side_effect=stop_monitor)
    )
    monitor_factory = Mock(side_effect=[monitor])
    monkeypatch.setattr(proxy_module, "LogMonitor", monitor_factory)

    async def run_attempts():
        async with deadline:
            await proxy._run_attempts()

    async with asyncio.timeout(5):
        with pytest.raises(expected_error):
            await asyncio.create_task(run_attempts())

    assert stop_swallowed_cancel.is_set()
    monitor_factory.assert_called_once()
    monitor.stop.assert_awaited_once()
    proxy.oknte_process_manager.open_oknte.assert_awaited_once()
    proxy._kill_oknte_process.assert_not_awaited()
    proxy.kill_managed_process.assert_not_awaited()
    assert not proxy.run_complete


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
    (
        "start",
        "success",
        "failed",
        "end",
        "trailing",
        "exit_on_finish",
        "terminal_log",
        "cinema_logs",
        "attempts",
        "expected_status",
    ),
    [
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            1,
            "仅影院约会失败，已停止整轮重试（未识别到可选约会角色）",
            id="cinema-only-no-target",
        ),
        pytest.param(
            True,
            "[]",
            "['Cinema Date']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            1,
            "仅影院约会失败，已停止整轮重试（未识别到可选约会角色）",
            id="localized-summary-without-claim",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            [
                "CinemaDateTask:找到目标 娜娜莉 但不可用\n",
                "CinemaDateTask:left_click fallback_target (100, 100)\n",
            ],
            2,
            "OK-NTE 日常任务失败: 影院约会（已尝试备用角色，约会结果未确认）",
            id="fallback-clicked-without-confirmed-team-keeps-retrying",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            False,
            "",
            [
                "CinemaDateTask:找到目标 娜娜莉 但不可用\n",
                "CinemaDateTask:未找到任何可选目标，结束任务\n",
            ],
            1,
            "仅影院约会失败，已停止整轮重试（指定的约会角色当前不可选）",
            id="exit-off-and-unavailable-target-priority",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:影院约会准备失败, 重试已用尽\n"],
            2,
            "OK-NTE 日常任务失败: 影院约会（约会准备失败，OK-NTE 已用尽内部重试）",
            id="prepare-timeout-keeps-retrying",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            [],
            2,
            "OK-NTE 日常任务失败: 影院约会（OK-NTE 未提供具体的失败原因）",
            id="unknown-reason-keeps-retrying",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会', '喷泉签到']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            2,
            "OK-NTE 日常任务失败: 喷泉签到、影院约会",
            id="another-failure-summary-only",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会', '异象家具']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            [
                "CinemaDateTask:未找到任何可选目标\n",
                "DailyRoutineTask:任务失败: 影院约会\n",
                "DailyRoutineTask:开始任务: 异象家具\n",
                "DailyRoutineTask:任务失败: 异象家具\n",
            ],
            2,
            "OK-NTE 日常任务失败: 异象家具、影院约会",
            id="another-failure-with-details",
        ),
        pytest.param(
            False,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            2,
            "OK-NTE 日常任务失败: 影院约会",
            id="missing-start",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            False,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            2,
            "OK-NTE 日常任务失败: 影院约会",
            id="missing-end",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "DailyRoutineTask:开始任务: 喷泉签到\n",
            True,
            "Successfully Executed Task, Exiting Game and App!\n",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            2,
            "OK-NTE 日常任务未确认正常结束",
            id="trailing-routine-log",
        ),
        pytest.param(
            True,
            "['日常领取']",
            "['影院约会']",
            True,
            "",
            True,
            "Successfully Executed Task, Exiting Game and App!\nResolution Error",
            ["CinemaDateTask:未找到任何可选目标，结束任务\n"],
            2,
            "OK-NTE 游戏分辨率不符合要求",
            id="fatal-log",
        ),
    ],
)
async def test_daily_retry_uses_complete_cinema_failure_summary(
    tmp_path,
    monkeypatch,
    start,
    success,
    failed,
    end,
    trailing,
    exit_on_finish,
    terminal_log,
    cinema_logs,
    attempts,
    expected_status,
):
    _root, script, user = await create_runtime_tree(user_id=str(uuid.uuid4()))
    log_path = tmp_path / "ok-script.log"
    log_path.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False},
            Run={"RunTimesLimit": 2},
            Script={
                "ScriptPath": log_path,
                "LogPath": log_path,
                "ConfigPath": tmp_path,
            },
        )
    )
    account = await activate_config(
        OkNteUserConfig(
            Task={"TaskIndex": "2", "ExitOnFinish": exit_on_finish},
            Notify={"PushLogMode": "关闭"},
        )
    )
    proxy = build_worker(AutoProxyTask, script, user, config, account)
    assert await proxy.check() is None
    await proxy.prepare()

    lines = []
    if start:
        lines.append("DailyRoutineTask:开始执行日常任务\n")
    lines.append("DailyRoutineTask:开始任务: 影院约会\n")
    lines.extend(cinema_logs)
    if "DailyRoutineTask:任务失败: 影院约会\n" not in cinema_logs:
        lines.append("DailyRoutineTask:任务失败: 影院约会\n")
    lines.extend(
        [
            f"DailyRoutineTask:info_set success {success}\n",
            f"DailyRoutineTask:info_set failed {failed}\n",
            "DailyRoutineTask:info_set skipped []\n",
        ]
    )
    if end:
        lines.append("DailyRoutineTask:结束执行日常任务\n")
    if trailing:
        lines.append(trailing)
    if terminal_log:
        lines.append(terminal_log)

    async def deliver_log(*args, **kwargs):
        asyncio.get_running_loop().call_soon(
            lambda: asyncio.create_task(proxy.check_log(lines, proxy.log_start_time))
        )

    startup = AsyncMock()
    monkeypatch.setattr(proxy.oknte_process_manager, "open_oknte", startup)
    monkeypatch.setattr(
        proxy_module,
        "LogMonitor",
        Mock(
            side_effect=lambda *args: Mock(
                start_monitor_file=deliver_log, stop=AsyncMock()
            )
        ),
    )
    monkeypatch.setattr(
        proxy, "watch_game_maintenance", AsyncMock(side_effect=asyncio.CancelledError)
    )
    monkeypatch.setattr(proxy, "set_oknte", AsyncMock())
    monkeypatch.setattr(proxy, "run_user_scripts_before", AsyncMock())
    cleanup = AsyncMock()
    monkeypatch.setattr(proxy, "kill_managed_process", cleanup)
    notice = AsyncMock()
    monkeypatch.setattr(Notify, "send_notice", notice)
    monkeypatch.setattr(proxy_module.asyncio, "sleep", AsyncMock())

    await proxy._run_attempts()

    assert startup.await_count == attempts
    assert cleanup.await_count == attempts
    assert user.status == "异常"
    assert proxy.cur_user_log.status == expected_status
    if attempts == 1:
        assert proxy.cur_user_log.status in notice.await_args.args[0].message


def _failed_task(name: str, *details: str) -> str:
    return "\n".join(
        [
            f"DailyRoutineTask:开始任务: {name}",
            *details,
            f"DailyRoutineTask:任务失败: {name}\n",
        ]
    )


def _daily_round(
    details: str = "",
    *,
    failed: list[str] | None = None,
    success: list[str] | None = None,
    end: bool = True,
) -> str:
    return (
        "DailyRoutineTask:开始执行日常任务\n"
        + details
        + f"DailyRoutineTask:info_set success {['日常领取'] if success is None else success!r}\n"
        + f"DailyRoutineTask:info_set failed {failed or []!r}\n"
        + "DailyRoutineTask:info_set skipped []\n"
        + ("DailyRoutineTask:结束执行日常任务\n" if end else "")
    )


_NO_CINEMA_TARGET = "CinemaDateTask:未找到任何可选目标"
_NO_CLAIM_REWARD = "无法找到活跃度奖励领取框"
_ACTIVITY_CLAIMED = "DailyClaimTask:活跃度奖励已领取"
_CLAIM_START = "DailyRoutineTask:开始任务: 日常领取"
_CLAIM_DONE = "DailyRoutineTask:任务完成: 日常领取"
_FAILURE_PREFIX = "OK-NTE 日常任务失败: "


@pytest.mark.parametrize("cinema_first", [True, False])
def test_daily_failures_keep_detail_order_and_append_summary_items(cinema_first):
    cinema = _failed_task("Cinema Date", _NO_CINEMA_TARGET)
    others = _failed_task("异象家具") + _failed_task("委托") + _failed_task("异象家具")
    log = _daily_round(
        cinema + others if cinema_first else others + cinema,
        failed=["每日签到", "影院约会", "委托", "Daily Claim", "日常领取", "每日签到"],
    )
    result = proxy_module._analyze_oknte_daily_log(log, daily_activity_required=True)
    assert (
        result.error == _FAILURE_PREFIX + "异象家具、委托、每日签到、日常领取、影院约会"
    )
    assert not result.stop_retry


@pytest.mark.parametrize(
    ("name", "readings", "exit_hint", "same_segment", "exempt"),
    [
        ("异象追猎", [60, 59], True, True, True),
        ("异象追猎", [59, 60], True, True, False),
        ("异象界域", [39], True, True, True),
        ("异象界域", [40], True, True, False),
        ("异象追猎", [0], True, True, False),
        ("异象界域", [], True, True, False),
        ("异象追猎", [59], False, True, False),
        ("异象追猎", [59], True, False, False),
    ],
)
def test_daily_stamina_exemption(name, readings, exit_hint, same_segment, exempt):
    hints = [f"info_set 当前体力 {reading}" for reading in readings]
    if exit_hint:
        hints.append("体力不足，退出")
    details = (
        _failed_task(name, *hints)
        if same_segment
        else "DailyRoutineTask:开始任务: 其他任务\n"
        + "\n".join(hints)
        + "\n"
        + _failed_task(name)
    )
    result = proxy_module._analyze_oknte_daily_log(
        _daily_round(details, failed=[name]), daily_activity_required=True
    )
    assert result.error == (None if exempt else _FAILURE_PREFIX + name)
    assert not result.stop_retry


@pytest.mark.parametrize(
    ("details", "failed", "expected"),
    [
        (
            _failed_task("Daily Claim", _NO_CLAIM_REWARD),
            [],
            _FAILURE_PREFIX + "日常领取",
        ),
        (
            "DailyRoutineTask:开始任务: 委托\n"
            + _NO_CLAIM_REWARD
            + "\nDailyRoutineTask:任务失败: 日常领取\n",
            ["日常领取"],
            _FAILURE_PREFIX + "日常领取",
        ),
        (
            "DailyRoutineTask:开始任务: 委托\n" + _NO_CLAIM_REWARD + "\n",
            [],
            "OK-NTE 日常任务未完成日常领取",
        ),
        (_NO_CLAIM_REWARD + "\n", [], "OK-NTE 日常任务未完成日常领取"),
        (
            f"{_CLAIM_START}\n{_ACTIVITY_CLAIMED}\n{_CLAIM_DONE}\n",
            [],
            None,
        ),
        (
            f"{_CLAIM_DONE}\n" + _failed_task("日常领取", _NO_CLAIM_REWARD),
            [],
            _FAILURE_PREFIX + "日常领取",
        ),
    ],
)
def test_daily_claim_exemption_is_scoped(details, failed, expected):
    log = _daily_round(details, failed=failed, success=[])
    result = proxy_module._analyze_oknte_daily_log(log, daily_activity_required=True)
    assert result.error == expected


@pytest.mark.parametrize("claim_required", [False, True], ids=["disabled", "missing"])
async def test_effective_daily_claim_config_controls_verdict(
    stall_proxy, tmp_path, monkeypatch, claim_required
):
    proxy = stall_proxy
    assert proxy.daily_claim_required is True
    proxy.native_base = True
    proxy.script_config_path = tmp_path / "configs"
    proxy.script_config_path.mkdir()
    items = [] if claim_required else [{"id": "daily_claim", "enabled": False}]
    routine = proxy.script_config_path / "DailyRoutineTask.json"
    routine.write_text(json.dumps({"Routine Items": items}), encoding="utf-8")
    monkeypatch.setattr(proxy_module, "user_uses_quick_config", lambda _: False)
    monkeypatch.setattr(proxy.oknte_process_manager, "kill", AsyncMock())
    monkeypatch.setattr(
        proxy.oknte_process_manager, "confirm_stopped", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(process, "kill_process", AsyncMock())

    await proxy.set_oknte()

    assert proxy.daily_claim_required is claim_required
    proxy.task_index = 2
    now = datetime.now().astimezone()
    proxy.cur_user_log = await proxy.cur_user_item.add_log_record(now, LogRecord())
    await proxy.check_log([_daily_round(success=[]), "END:42\n"], now)
    assert proxy.cur_user_item.status == ("异常" if claim_required else "完成")
    if claim_required:
        assert proxy.cur_user_log.status == "OK-NTE 日常任务未完成日常领取"
    else:
        incomplete = proxy_module._analyze_oknte_daily_log(
            _daily_round(success=[], end=False),
            daily_activity_required=proxy.daily_activity_required,
            daily_claim_required=False,
        )
        assert incomplete.error == "OK-NTE 日常任务未完成日常领取"


@pytest.mark.parametrize(
    ("name", "details"),
    [
        ("异象追猎", ("info_set 当前体力 59", "体力不足，退出")),
        ("异象界域", ("info_set 当前体力 39", "体力不足，退出")),
    ],
)
@pytest.mark.parametrize(
    ("cinema_reason", "detail", "stop"),
    [
        (_NO_CINEMA_TARGET, "未识别到可选约会角色", True),
        ("CinemaDateTask:找到目标 娜娜莉 但不可用", "指定的约会角色当前不可选", True),
        ("未知日志", "OK-NTE 未提供具体的失败原因", False),
        (
            "CinemaDateTask:影院约会准备失败, 重试已用尽",
            "约会准备失败，OK-NTE 已用尽内部重试",
            False,
        ),
        (
            "CinemaDateTask:left_click fallback_target",
            "已尝试备用角色，约会结果未确认",
            False,
        ),
    ],
)
def test_cinema_retry_when_other_task_is_exempt(
    name, details, cinema_reason, detail, stop
):
    cinema = _failed_task("影院约会", cinema_reason)
    exempt = _failed_task(name, *details)
    result = proxy_module._analyze_oknte_daily_log(
        _daily_round(cinema + exempt, failed=["Cinema Date", name], success=[]),
        daily_activity_required=True,
    )
    prefix = "仅影院约会失败，已停止整轮重试" if stop else _FAILURE_PREFIX + "影院约会"
    assert result.error == f"{prefix}（{detail}）"
    assert result.cinema_only
    assert result.stop_retry is stop

    result = proxy_module._analyze_oknte_daily_log(
        _daily_round(cinema + exempt + _failed_task(name), failed=["影院约会", name]),
        daily_activity_required=True,
    )
    assert result.error == _FAILURE_PREFIX + f"{name}、影院约会"
    assert not result.stop_retry


def test_cinema_stop_retry_splits_confirmed_claim_from_missing_reward_box():
    cinema = _failed_task("影院约会", _NO_CINEMA_TARGET)
    confirmed_claim = f"{_CLAIM_START}\n{_ACTIVITY_CLAIMED}\n{_CLAIM_DONE}\n"
    confirmed = proxy_module._analyze_oknte_daily_log(
        _daily_round(
            cinema + confirmed_claim, failed=["影院约会"], success=["日常领取"]
        ),
        daily_activity_required=True,
    )
    assert confirmed.error == "仅影院约会失败，已停止整轮重试（未识别到可选约会角色）"
    assert confirmed.cinema_only
    assert confirmed.stop_retry

    missing_box = _failed_task("日常领取", _NO_CLAIM_REWARD)
    unconfirmed = proxy_module._analyze_oknte_daily_log(
        _daily_round(cinema + missing_box, failed=["影院约会", "日常领取"], success=[]),
        daily_activity_required=True,
    )
    assert unconfirmed.error == _FAILURE_PREFIX + "日常领取、影院约会"
    assert not unconfirmed.cinema_only
    assert not unconfirmed.stop_retry


@pytest.mark.parametrize(
    "other_claim_error",
    [
        "DailyClaimTask:领取失败: 邮件",
        "DailyClaimTask:无法找到环期任务面板",
    ],
)
def test_claim_mixed_error_is_not_exempt_and_blocks_cinema_stop_retry(
    other_claim_error,
):
    cinema = _failed_task("影院约会", _NO_CINEMA_TARGET)
    claim = _failed_task("日常领取", _ACTIVITY_CLAIMED, other_claim_error)
    result = proxy_module._analyze_oknte_daily_log(
        _daily_round(cinema + claim, failed=["影院约会", "日常领取"], success=[]),
        daily_activity_required=True,
    )
    assert result.error == _FAILURE_PREFIX + "日常领取、影院约会"
    assert not result.cinema_only
    assert not result.stop_retry
    assert _resolve_push_details(claim) == ["❌ 失败: 日常领取"]


def _resolve_push_details(log):
    pipeline = proxy_module.log_box.LogPipeline()
    for rule in OKNTE_PUSH_RULES:
        pipeline.add_rule(*rule)
    pipeline.postprocessors.append(oknte_resolve)
    for line in log.splitlines():
        pipeline.feed(line)
    return [entry.text for entry in pipeline.finish()]


@pytest.mark.parametrize(
    ("retry", "expected"),
    [
        (f"{_CLAIM_START}\n{_CLAIM_DONE}\n", ["✅ 成功: 日常领取"]),
        (_failed_task("日常领取", _NO_CLAIM_REWARD), ["❌ 失败: 日常领取"]),
    ],
)
def test_claim_push_marker_does_not_leak_into_retry(retry, expected):
    first = _daily_round(f"{_CLAIM_START}\n{_ACTIVITY_CLAIMED}\n{_CLAIM_DONE}\n")
    assert _resolve_push_details(first + _daily_round(retry)) == expected


def test_claim_push_marker_on_interrupted_round_creates_no_node():
    interrupted = (
        f"DailyRoutineTask:开始执行日常任务\n{_CLAIM_START}\n{_ACTIVITY_CLAIMED}\n"
    )
    assert _resolve_push_details(interrupted + _daily_round(success=[])) == []
    assert _resolve_push_details(
        interrupted
        + _daily_round(success=[]).replace("skipped []", "skipped ['日常领取']")
    ) == ["⏭ 跳过: 日常领取"]
    assert _resolve_push_details(interrupted + _daily_round(f"{_CLAIM_DONE}\n")) == [
        "✅ 成功: 日常领取"
    ]


def test_localized_summary_unifies_task_identity_with_chinese_details():
    exempt_hunter = _failed_task("异象追猎", "info_set 当前体力 59", "体力不足，退出")
    exempt_only = proxy_module._analyze_oknte_daily_log(
        _daily_round(exempt_hunter, failed=["Anomaly Hunts"], success=["Daily Claim"]),
        daily_activity_required=True,
    )
    assert exempt_only.error is None
    assert not exempt_only.stop_retry

    real_failure = proxy_module._analyze_oknte_daily_log(
        _daily_round(
            _failed_task("异象家具"),
            failed=["Anomaly Furniture"],
            success=["Daily Claim"],
        ),
        daily_activity_required=True,
    )
    assert real_failure.error == _FAILURE_PREFIX + "异象家具"
    assert not real_failure.stop_retry

    cinema = _failed_task("影院约会", _NO_CINEMA_TARGET)
    cinema_with_exempt = proxy_module._analyze_oknte_daily_log(
        _daily_round(
            cinema + exempt_hunter,
            failed=["Cinema Date", "Anomaly Hunts"],
            success=["Daily Claim"],
        ),
        daily_activity_required=True,
    )
    assert (
        cinema_with_exempt.error
        == "仅影院约会失败，已停止整轮重试（未识别到可选约会角色）"
    )
    assert cinema_with_exempt.cinema_only
    assert cinema_with_exempt.stop_retry


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("info_set failed ['影院约会']", "info_set failed []"),
        ("info_set failed ['影院约会']", "info_set failed ['影院约会', 42]"),
        ("info_set failed ['影院约会']", "info_set failed [影院约会]"),
        (
            "info_set failed ['影院约会']",
            "info_set failed ['影院约会']\nDailyRoutineTask:info_set failed 未完成",
        ),
        ("info_set success ['日常领取']", "info_set success [1]"),
        ("info_set skipped []", "info_set skipped ('日常领取',)"),
        (
            "info_set skipped []",
            "info_set skipped []\nDailyRoutineTask:info_set skipped []",
        ),
        (
            "info_set failed ['影院约会']\nDailyRoutineTask:info_set skipped []",
            "info_set skipped []\nDailyRoutineTask:info_set failed ['影院约会']",
        ),
        (
            "任务失败: 影院约会",
            "任务失败: 影院约会\nDailyRoutineTask:任务失败: Cinema Date",
        ),
        ("开始任务: 影院约会", "开始任务: 委托"),
        ("DailyRoutineTask:结束执行日常任务\n", ""),
    ],
)
def test_incomplete_cinema_evidence_keeps_generic_failure(old, new):
    log = _daily_round(_failed_task("影院约会", _NO_CINEMA_TARGET), failed=["影院约会"])
    result = proxy_module._analyze_oknte_daily_log(
        log.replace(old, new), daily_activity_required=True
    )
    assert result.error == _FAILURE_PREFIX + "影院约会"
    assert not result.cinema_only
    assert not result.stop_retry


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        (
            _daily_round(_failed_task("异象家具"), failed=["异象家具"]),
            _daily_round(),
            None,
        ),
        (
            _daily_round(),
            _daily_round(_failed_task("委托"), failed=["委托"]),
            _FAILURE_PREFIX + "委托",
        ),
        (
            _daily_round(f"{_CLAIM_START}\n{_ACTIVITY_CLAIMED}\n{_CLAIM_DONE}\n"),
            _daily_round(_failed_task("日常领取"), failed=["日常领取"]),
            _FAILURE_PREFIX + "日常领取",
        ),
        (
            _daily_round(),
            _daily_round(end=False) + "DailyRoutineTask error\n",
            "OK-NTE 日常任务未确认正常结束",
        ),
        (_daily_round(), _daily_round(end=False), None),
        (
            _daily_round(),
            "DailyRoutineTask:开始任务: 日常领取\n",
            "OK-NTE 日常任务未确认正常结束",
        ),
        (
            _daily_round(_failed_task("委托"), failed=["委托"]),
            "DailyRoutineTask:cleanup\n",
            _FAILURE_PREFIX + "委托",
        ),
        (_daily_round(), "DailyRoutineTask:cleanup\n", None),
        (
            _daily_round(
                _failed_task("影院约会", _NO_CINEMA_TARGET), failed=["影院约会"]
            ),
            "DailyRoutineTask:cleanup\n",
            _FAILURE_PREFIX + "影院约会",
        ),
        (
            _daily_round(
                _failed_task("影院约会", _NO_CINEMA_TARGET), failed=["影院约会"]
            ),
            _failed_task("日常领取"),
            _FAILURE_PREFIX + "日常领取",
        ),
    ],
)
def test_daily_verdict_only_uses_latest_round(first, last, expected):
    result = proxy_module._analyze_oknte_daily_log(
        first + last, daily_activity_required=True
    )
    assert result.error == expected
    assert not result.stop_retry


def test_extra_or_malformed_failed_summary_keeps_valid_failures():
    log = (
        "DailyRoutineTask:开始执行日常任务\n"
        "DailyRoutineTask:info_set success ['日常领取']\n"
        "DailyRoutineTask:info_set failed ['委托']\n"
        "DailyRoutineTask:info_set failed: count 1\n"
        "DailyRoutineTask:info_set failed 未完成\n"
        "DailyRoutineTask:info_set skipped []\n"
        "DailyRoutineTask:结束执行日常任务\n"
    )
    result = proxy_module._analyze_oknte_daily_log(log, daily_activity_required=True)
    assert result.error == _FAILURE_PREFIX + "委托"
    assert not result.cinema_only
    assert not result.stop_retry


async def test_daily_summary_without_details_is_used_after_completion(stall_proxy):
    proxy = stall_proxy
    proxy.task_index = 2
    now = datetime.now().astimezone()
    proxy.cur_user_log = await proxy.cur_user_item.add_log_record(now, LogRecord())
    await proxy.check_log(
        [
            "DailyRoutineTask:info_set failed ['Cinema Date', '异象家具']\n",
            "END:42\n",
        ],
        now,
    )
    assert proxy.cur_user_log.status == _FAILURE_PREFIX + "异象家具、影院约会"
    assert not proxy._stop_daily_retry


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
    save_history = AsyncMock()
    monkeypatch.setattr(History, "record", save_history)

    await proxy.run()

    records = [call.args[0] for call in save_history.await_args_list]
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
@pytest.mark.parametrize(
    "already_claimed", [False, True], ids=["missing-reward-box", "already-claimed"]
)
async def test_final_report_keeps_real_failures_and_reconciles_stamina(
    tmp_path, monkeypatch, mode, already_claimed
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
    uid = config.users.add(
        OkNteUserConfig,
        payload={"Task": {"TaskIndex": "2"}, "Notify": {"PushLogMode": mode}},
    )
    await config.users.commit()
    root, script, user = await create_runtime_tree(
        script_id=str(uuid.uuid4()), user_id=str(uid)
    )
    expander = OkNteExpander(script, config)

    lines = [
        f"{_CLAIM_START}\n",
        f"{_ACTIVITY_CLAIMED}\n" if already_claimed else f"{_NO_CLAIM_REWARD}\n",
        f"{_CLAIM_DONE}\n"
        if already_claimed
        else "DailyRoutineTask:任务失败: 日常领取\n",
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
    monkeypatch.setattr(History, "record", AsyncMock())
    monkeypatch.setattr(Notify, "push_statistics_report", AsyncMock())
    push_result = AsyncMock()
    publish = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push_result)
    monkeypatch.setattr(Publisher, "send", publish)
    detection = Mock()
    monkeypatch.setattr(proxy_module, "point", detection)

    started = datetime.now().replace(microsecond=0)
    await expander.run()

    assert expander.error is None
    assert user.status == "异常"
    assert "上一账号" not in script.log
    push_result.assert_awaited_once()
    assert push_result.await_args.kwargs["task_info"] is root
    report = push_result.await_args.kwargs["report"]
    assert isinstance(report, TaskResultReport)
    assert report.start_time == expander.begin_time
    assert started <= datetime.fromisoformat(report.start_time)
    assert report.start_time <= report.end_time
    assert datetime.fromisoformat(report.end_time) <= datetime.now()
    assert report.completed_count == 0
    assert report.uncompleted_count == 1
    assert report.template_fields == {
        "title": "自动代理任务报告",
        "script_name": script.name,
    }
    assert user.name in report.result
    assert user.result in report.result
    failures = "委托" if already_claimed else "日常领取、委托"
    assert _FAILURE_PREFIX + failures in user.result
    assert _FAILURE_PREFIX + failures in report.result
    if already_claimed:
        assert "✅ 成功: 日常领取（当日已领取）" in report.result
        detection.assert_any_call(
            ANY, "special", state="matched", key="oknte.activity_already_claimed"
        )
    else:
        assert not any(
            call.kwargs.get("key") == "oknte.activity_already_claimed"
            for call in detection.call_args_list
        )
    assert not any(
        call.kwargs.get("type") == protocol.TASK_NOTICE
        and call.kwargs["data"].level == "error"
        for call in publish.await_args_list
    )
    if mode == "汇总":
        assert script.log.splitlines()[-4:] == [
            "✅ 成功: 日常领取（当日已领取）, 周本"
            if already_claimed
            else "✅ 成功: 周本",
            "⏭ 跳过: 清扫",
            "❌ 失败: 委托" if already_claimed else "❌ 失败: 日常领取, 委托",
            "⚡ 剩余体力: 60",
        ]
        assert user._completion_details == tuple(script.log.splitlines()[-4:])
    else:
        details = script.log.splitlines()[-5:]
        assert all(re.match(r"\d{2}:\d{2} - ", line) for line in details)
        assert [line.split(" - ", 1)[1] for line in details] == [
            "✅ 成功: 日常领取（当日已领取）"
            if already_claimed
            else "❌ 失败: 日常领取",
            "✅ 成功: 周本",
            "❌ 失败: 委托",
            "⏭ 跳过: 清扫",
            "⚡ 剩余体力: 60",
        ]
        assert user._completion_details == tuple(details)


async def test_final_report_records_multi_failure_attempts_without_node_push(
    tmp_path, monkeypatch
):
    log_path = tmp_path / "ok-script.log"
    log_path.touch()
    program = tmp_path / "ok-nte.exe"
    program.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False, "CloseOnFinish": False},
            Run={"RunTimesLimit": 2, "failure_replay_enabled": True},
            Script={
                "ScriptPath": program,
                "LogPath": log_path,
                "ConfigPath": tmp_path / "configs",
                "SuccessLog": "END:42",
            },
        )
    )
    uid = config.users.add(
        OkNteUserConfig,
        payload={"Task": {"TaskIndex": "2"}, "Notify": {"PushLogMode": "关闭"}},
    )
    await config.users.commit()
    root, script, user = await create_runtime_tree(
        script_id=str(uuid.uuid4()), user_id=str(uid)
    )
    expander = OkNteExpander(script, config)

    lines = [
        _daily_round(
            _failed_task("影院约会", _NO_CINEMA_TARGET) + _failed_task("异象家具"),
            failed=["Cinema Date", "异象家具", "委托"],
        ),
        "END:42\n",
    ]
    from types import SimpleNamespace

    from auto_mas_core import Plugin

    replay = AsyncMock(
        return_value=SimpleNamespace(path=tmp_path / "replay.mp4", archive_mode="copy")
    )
    lookup = Plugin.services.get
    monkeypatch.setattr(
        Plugin.services,
        "get",
        lambda key, *args: replay if key == "obs.save_replay" else lookup(key, *args),
    )
    startup = AsyncMock()
    monkeypatch.setattr(proxy_module.OkNteProcessManager, "open_oknte", startup)

    def build_monitor(_time_range, _time_format, callback):
        async def start_monitor(*_args):
            await callback(lines, datetime.now().astimezone())

        return Mock(start_monitor_file=start_monitor, stop=AsyncMock())

    monkeypatch.setattr(proxy_module, "LogMonitor", build_monitor)
    monkeypatch.setattr(AutoProxyTask, "set_oknte", AsyncMock())
    monkeypatch.setattr(
        AutoProxyTask,
        "watch_game_maintenance",
        AsyncMock(side_effect=asyncio.CancelledError),
    )
    monkeypatch.setattr(proxy_module.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(Notify, "send_notice", AsyncMock())
    monkeypatch.setattr(proxy_module.OkNteProcessManager, "kill", AsyncMock())
    monkeypatch.setattr(process, "kill_process", AsyncMock(return_value=True))
    monkeypatch.setattr(process, "is_process_stopped", AsyncMock(return_value=True))
    save_history = AsyncMock()
    monkeypatch.setattr(History, "record", save_history)
    monkeypatch.setattr(Notify, "push_statistics_report", AsyncMock())
    push_result = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push_result)

    await expander.run()

    expected = _FAILURE_PREFIX + "异象家具、委托、影院约会"
    assert expander.error is None
    assert user.status == "异常"
    assert startup.await_count == 2
    replay.assert_awaited_once_with()
    assert save_history.await_count == 2
    records = [call.args[0] for call in save_history.await_args_list]
    assert [record.message for record in records] == [expected, expected]
    assert not records[0].attachments
    (video,) = records[1].attachments
    assert video.path == tmp_path / "replay.mp4" and video.role == "failure_replay"
    assert expected in user.result
    assert expected in script.log
    push_result.assert_awaited_once()
    report = push_result.await_args.kwargs["report"]
    assert isinstance(report, TaskResultReport)
    assert expected in report.result
    assert not user._completion_details
