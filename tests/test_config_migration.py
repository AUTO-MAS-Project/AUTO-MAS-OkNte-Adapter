"""Persisted OK-NTE payloads and plan day boundaries."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from app.config import ConfigCollection

from auto_mas_oknte_adapter.config import OkNteConfig, OkNtePlanConfig


def accounts(entries):
    return {
        "order": [{"uid": uid, "type": "OkNteUserConfig"} for uid in entries],
        "data": {uid: {"Info": {"Name": name}} for uid, name in entries.items()},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("has_current", [False, True])
async def test_saved_user_data_migrates_to_users_without_losing_order(has_current):
    first, second, shared = (str(uuid4()) for _ in range(3))
    payload = {
        "UserData": accounts({first: "legacy", shared: "old"}),
    }
    if has_current:
        payload["users"] = accounts({second: "new", shared: "current"})
    scripts = ConfigCollection.build([OkNteConfig])
    await scripts.activate()
    key = scripts.add(OkNteConfig, payload=payload)
    await scripts.commit()
    script = scripts[key]

    assert script.UserData is script.users
    expected = {first: "legacy", shared: "current" if has_current else "old"}
    if has_current:
        expected[second] = "new"
    assert {str(uid): user.info.name for uid, user in script.users.items()} == expected
    persisted = script.model_dump(context={"audience": "persist"})
    assert "UserData" not in persisted
    for uid, account in script.users.items():
        assert account.Info.Name == expected[str(uid)]
        assert account.Info.PlanMode == account.info.plan_mode
        saved = persisted["users"]["data"][str(uid)]
        assert "Info" not in saved
        assert saved["info"]["name"] == account.info.name
    assert set(persisted["users"]["data"]) == set(expected)


@pytest.mark.asyncio
async def test_launch_defaults_and_close_policy_apply_once_on_upgrade():
    scripts = ConfigCollection.build([OkNteConfig])
    await scripts.activate()
    old_id = scripts.add(
        OkNteConfig, payload={"Game": {"Enabled": False, "CloseOnFinish": True}}
    )
    new_id = scripts.add(OkNteConfig)
    await scripts.commit()
    old, fresh = scripts[old_id], scripts[new_id]

    assert old.Game.LaunchMode == "LauncherUi"
    assert not old.Game.CloseOnFinish
    assert old.Game.ClosePolicyMigrationVersion == 1
    assert fresh.Game.LaunchMode == "Autoplay"

    old.Game.CloseOnFinish = True
    await old.commit()
    reloaded_id = scripts.add(
        OkNteConfig,
        payload=old.model_dump(context={"audience": "persist"}),
        regenerate_uuids=True,
    )
    await scripts.commit()
    assert scripts[reloaded_id].Game.CloseOnFinish
    assert scripts[reloaded_id].Game.ClosePolicyMigrationVersion == 1


@pytest.mark.asyncio
async def test_plan_projects_host_name_and_switches_at_beijing_five():
    plans = ConfigCollection.build([OkNtePlanConfig])
    await plans.activate()
    key = plans.add(OkNtePlanConfig, payload={"info": {"name": "Week plan"}})
    await plans.commit()
    plan = plans[key]
    assert plan.Info.Name == plan.info.name == "Week plan"
    plan.Info.Name = "Renamed"
    await plan.commit()
    assert plan.info.name == "Renamed"

    beijing = timezone(timedelta(hours=8))
    boundary = datetime(2026, 11, 23, 5, tzinfo=beijing)
    assert plan.current_group(boundary - timedelta(seconds=1)) == "Sunday"
    assert plan.current_group(boundary) == "Monday"


@pytest.mark.asyncio
async def test_plan_normalizes_legacy_days_container_with_explicit_override():
    plans = ConfigCollection.build([OkNtePlanConfig])
    await plans.activate()
    key = plans.add(
        OkNtePlanConfig,
        payload={
            "Info": {"Name": "Legacy Days", "Mode": "Rotate", "RotateDays": 10},
            "Days": {
                "Monday": {"Key": {"Configs": {"DailyRoutineTask.json": {"A": 1}}}},
                "8": {"Key": {"Configs": {"DailyRoutineTask.json": {"B": 2}}}},
                "ALL": {"Key": {"Configs": {"DailyRoutineTask.json": {"C": 3}}}},
            },
            "Monday": {"Key": {"Configs": {"DailyRoutineTask.json": {"A": 99}}}},
        },
    )
    await plans.commit()
    plan = plans[key]
    assert plan.Monday.Key.Configs == {"DailyRoutineTask.json": {"A": 99}}
    assert plan.Day8.Key.Configs == {"DailyRoutineTask.json": {"B": 2}}
    assert plan.ALL.Key.Configs == {"DailyRoutineTask.json": {"C": 3}}


def test_desktop_actions_import_and_dispatch(monkeypatch):
    from auto_mas_oknte_adapter import desktop_actions
    from auto_mas_oknte_adapter.tools import launcher_start

    assert desktop_actions.PLUGIN_PATH

    monkeypatch.setattr(launcher_start, "start_game_via_launcher", lambda **_: True)
    assert desktop_actions.run_action(
        "oknte_start_game", {"launcher_path": "fake.exe"}
    ) == (0, None)

    monkeypatch.setattr(launcher_start, "start_game_via_launcher", lambda **_: False)
    assert desktop_actions.run_action(
        "oknte_start_game", {"launcher_path": "fake.exe"}
    ) == (1, None)

    monkeypatch.setattr(
        launcher_start, "detect_game_maintenance_text", lambda: "维护通知"
    )
    assert desktop_actions.run_action("oknte_detect_maintenance", {}) == (0, "维护通知")

    with pytest.raises(RuntimeError):
        desktop_actions.run_action("oknte_unknown_action", {})
