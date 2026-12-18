from auto_mas_core import GameEntry
from auto_mas_core.host.config import RefField

from auto_mas_oknte_adapter.client_binding import AccountClientBinding, ClientBinding


async def test_client_options_and_account_inheritance():
    client = GameEntry.build(payload={"info": {"type": "client"}})
    emulator = GameEntry.build(payload={"info": {"type": "emulator"}})
    await client.activate()
    await emulator.activate()
    for binding in (ClientBinding, AccountClientBinding):
        spec = next(
            item
            for item in binding.model_fields["game_id"].metadata
            if isinstance(item, RefField)
        )
        assert spec.accepts(client)
        assert not spec.accepts(emulator)
        assert spec.default == "-"
        assert ("@parent" in spec.allow_values) == (binding is AccountClientBinding)
        assert spec.on_delete_callback is not None


async def test_client_lookup_and_cleanup_share_the_device(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    import pytest
    from app.config import ConfigCollection, config_manager

    from auto_mas_oknte_adapter import auto_proxy
    from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask
    from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
    from auto_mas_oknte_adapter.expander import OkNteExpander
    from tests.support import activate_config, create_runtime_tree

    games = ConfigCollection.build([GameEntry])
    monkeypatch.setitem(config_manager._collections, "games", games)
    await games.activate()
    a, b = [
        games.add(GameEntry, payload={"info": {"type": "client"}}) for _ in range(2)
    ]
    await games.commit()
    config = await activate_config(
        OkNteConfig.build(
            payload={
                "game": {"game_id": str(a)},
                "Game": {"Enabled": True, "Type": "Client", "CloseOnFinish": True},
            }
        )
    )
    uid = config.users.add(OkNteUserConfig, payload={"game": {"game_id": str(b)}})
    await config.users.commit()
    account = config.users[uid]
    root, script, user = await create_runtime_tree(user_id=str(uuid4()))

    def handle(name):
        exe = tmp_path / name
        exe.touch()
        info = SimpleNamespace(type="client", path=None, launch_path=exe)
        return SimpleNamespace(
            control=SimpleNamespace(config=SimpleNamespace(info=info))
        )

    parent = handle("parent.exe")
    independent = handle("account.exe")
    expander = OkNteExpander(script, config, device=parent)
    assert config.game.game_id == a
    assert account.game.game_id == b
    for target, device in [(b, independent), ("@parent", parent)]:
        account.game.game_id = target
        await account.commit()
        worker = AutoProxyTask(expander, user, account, device=device)
        assert worker._resolve_launcher_path() == device.control.config.info.launch_path
        assert worker.game_manager._device is device

    account.game.game_id = b
    await account.commit()
    account.game.game_id = "-"
    await account.commit()
    assert account.game.game_id == "-"
    kill = AsyncMock()
    monkeypatch.setattr(auto_proxy.process, "kill_process", kill)
    worker = AutoProxyTask(expander, user, account, device=None)
    assert worker.game_manager is None
    assert worker._resolve_launcher_path() is None
    with pytest.raises(RuntimeError, match="请绑定异环客户端"):
        await worker._mas_launch_game_before_task()
    config.Game.LaunchBeforeTask = False
    await config.commit()
    worker = AutoProxyTask(expander, user, account, device=None)
    assert worker.game_manager is None
    await worker._kill_game_process()
    kill.assert_not_awaited()
