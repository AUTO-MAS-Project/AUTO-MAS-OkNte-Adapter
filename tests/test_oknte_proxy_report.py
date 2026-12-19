import json
import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.core import Config, Notify
from app.core.notify.tasks import NotificationTasks
from app.models.config.queue import Webhook
from app.models.config.setting import GlobalConfig
from app.models.config.tools import ToolsConfig
from app.models.task import TaskUserItem

from auto_mas_oknte_adapter import expander as expander_module
from auto_mas_oknte_adapter.auto_proxy import UTC4, AutoProxyTask
from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
from auto_mas_oknte_adapter.expander import OkNteExpander
from tests.support import activate_config, create_runtime_tree

FAILURE_REASON = "启动游戏失败"
WEBHOOK_URL = "https://example.invalid/oknte"

REPORT_CASES = [
    pytest.param(("完成", "完成"), 2, 0, id="completed"),
    pytest.param(("完成", "跳过"), 1, 0, id="completed-and-skipped"),
    pytest.param(("跳过", "跳过"), 0, 0, id="skipped"),
    pytest.param(("维护", "维护"), 0, 0, id="maintenance"),
    pytest.param(("维护", "异常"), 0, 1, id="maintenance-and-failed"),
    pytest.param(("异常",), 0, 1, id="unspawned-failed"),
]


async def make_expander(tmp_path):
    program = tmp_path / "ok-nte.exe"
    program.touch()
    config = await activate_config(
        OkNteConfig(
            Info={"RootPath": tmp_path},
            Game={"Enabled": False},
            Script={
                "ScriptPath": program,
                "LogPath": tmp_path / "logs",
                "ConfigPath": tmp_path / "configs",
            },
        )
    )
    uid = config.users.add(OkNteUserConfig)
    await config.users.commit()
    _, script, user = await create_runtime_tree(
        script_id=str(uuid.uuid4()), user_id=str(uid)
    )
    return OkNteExpander(script, config), user, config.users[uid]


async def prepare_report(tmp_path, outcomes):
    expander, first_user, _ = await make_expander(tmp_path)
    script = expander.script_info
    users = [first_user]
    if len(outcomes) > 1:
        uid = script.users.add(
            TaskUserItem, payload={"info": {"user_id": "second", "name": "第二账号"}}
        )
        await script.users.commit()
        users.append(script.users[uid])
    await expander.prepare()
    for user, outcome in zip(users, outcomes, strict=True):
        maintenance = outcome == "维护"
        reason = {"维护": "游戏维护", "异常": FAILURE_REASON}.get(outcome, outcome)
        await expander.record_user_state(
            user, status="跳过" if maintenance else outcome, reason=reason
        )
        # 未派发的账号也可能已跳过或因配置被删除而异常。
        if maintenance:
            expander._proxy_tasks[user.uid] = SimpleNamespace(
                maintenance_skipped=True, push_log=[], push_log_mode="汇总"
            )
    return expander


@pytest.mark.parametrize(("outcomes", "completed", "uncompleted"), REPORT_CASES)
async def test_proxy_report_routes_account_outcomes(
    tmp_path, monkeypatch, outcomes, completed, uncompleted
):
    expander = await prepare_report(tmp_path, outcomes)
    push_result = AsyncMock()
    push_maintenance = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push_result)
    monkeypatch.setattr(expander_module, "push_maintenance_notice", push_maintenance)

    await expander.finish()

    if outcomes == ("维护", "维护"):
        assert expander.all_users_maintenance_skipped
        push_maintenance.assert_awaited_once_with(
            message=expander.maintenance_message, task_info=expander.task_info
        )
        push_result.assert_not_awaited()
    else:
        assert not expander.all_users_maintenance_skipped
        push_maintenance.assert_not_awaited()
        push_result.assert_awaited_once()
        report = push_result.await_args.kwargs["report"]
        assert report.completed_count == completed
        assert report.uncompleted_count == uncompleted
        if uncompleted:
            assert FAILURE_REASON in report.result


@pytest.mark.parametrize("boundary", ["check", "prepare", "empty", "waiting"])
async def test_proxy_report_requires_preparation_and_account_outcome(
    tmp_path, monkeypatch, boundary
):
    expander, user, _ = await make_expander(tmp_path)
    push_result = AsyncMock()
    monkeypatch.setattr(Notify, "push_proxy_result", push_result)
    if boundary == "empty":
        expander.script_info.users.remove(user.uid)
        await expander.script_info.users.commit()
        await expander.run()
    elif boundary == "waiting":
        await expander.prepare()
        await expander.finish()
    else:
        await user.set_state(status="跳过")
        if boundary == "check":
            monkeypatch.setattr(expander, "check", AsyncMock(return_value="检查失败"))
        else:
            monkeypatch.setattr(
                expander,
                "_recover_previous_run",
                AsyncMock(side_effect=OSError("恢复失败")),
            )
        await expander.run()
        assert expander.error is not None
    assert expander._prepared == (boundary in ("empty", "waiting"))
    push_result.assert_not_awaited()


@pytest.mark.parametrize(
    ("remaining_days", "reason"),
    [
        (-1, "今日代理次数已达上限, 跳过该账号"),
        (0, "账号剩余天数为 0, 跳过该账号"),
    ],
)
async def test_check_logs_skip_reason_on_real_task_user(
    tmp_path, remaining_days, reason
):
    expander, user, account = await make_expander(tmp_path)
    if remaining_days == 0:
        account.info.remained_day = 0
    else:
        expander.script_info._run_days = ("Monday",)
        expander.script_config.Run.ProxyTimesLimit = 1
        await expander.script_config.commit()
        account.Data.ProxyTimes = 1
        account.Data.LastProxyDate = datetime.now(tz=UTC4)
        assert expander.task_info.is_queue_task
    await account.commit()
    worker = AutoProxyTask(expander, user, account)

    assert await worker.check() is None

    assert user.status == "跳过"
    assert reason in user.result


@pytest.mark.parametrize(("outcomes", "completed", "uncompleted"), REPORT_CASES)
async def test_failure_only_policy_delivers_webhook(
    tmp_path, monkeypatch, outcomes, completed, uncompleted
):
    settings = await activate_config(
        GlobalConfig.build(
            payload={
                "Notify": {"SendTaskResultTime": "仅失败时", "IfSendStatistic": False}
            }
        )
    )
    webhooks = settings.Notify_CustomWebhooks
    webhooks.add(
        Webhook,
        payload={
            "Info": {"Enabled": True},
            "Data": {
                "Url": WEBHOOK_URL,
                "Template": '{"title": "{title}", "content": "{content}"}',
            },
        },
    )
    await webhooks.commit()
    tools = await activate_config(
        ToolsConfig.build(payload={"GameSign": {"NotifyEnabled": False}})
    )
    monkeypatch.setattr(Config, "setting", settings)
    monkeypatch.setattr(Config, "ToolsConfig", tools)

    requests = []

    async def capture_request(_transport, request):
        requests.append(request)
        return httpx.Response(200, json={})

    tasks = NotificationTasks()
    monkeypatch.setattr(Notify, "tasks", tasks)
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", capture_request
    )
    expander = await prepare_report(tmp_path, outcomes)

    try:
        with tasks.task_notification_batch(task_id=expander.task_info.task_id):
            await expander.finish()
        assert await tasks.drain_notifications(timeout=5)
    finally:
        await tasks.close()

    assert len(requests) == int(uncompleted > 0)
    if requests:
        (request,) = requests
        assert request.method == "POST"
        assert str(request.url) == WEBHOOK_URL
        content = json.loads(request.content)["content"]
        assert f"任务开始时间: {expander.begin_time}" in content
        assert "结束时间: " in content
        end_time = content.split("结束时间: ", 1)[1].splitlines()[0]
        assert expander.begin_time <= end_time
        assert datetime.fromisoformat(end_time) <= datetime.now()
        assert f"已完成数: {completed}, 未完成数: {uncompleted}" in content
        expected_user = list(expander.script_info.users.values())[-1].name
        assert expected_user in content
        assert FAILURE_REASON in content
