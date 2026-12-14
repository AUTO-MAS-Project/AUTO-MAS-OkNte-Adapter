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


async def test_client_lookup_and_cleanup_share_the_device(tmp_path):
    from types import SimpleNamespace
    from uuid import uuid4

    from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask
    from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
    from auto_mas_oknte_adapter.expander import OkNteExpander
    from tests.support import activate_config, create_runtime_tree

    config = await activate_config(
        OkNteConfig(Game={"Enabled": True, "Type": "Client", "CloseOnFinish": True})
    )
    account = await activate_config(OkNteUserConfig())
    root, script, user = await create_runtime_tree(user_id=str(uuid4()))

    def handle(name):
        exe = tmp_path / name
        exe.touch()
        info = SimpleNamespace(type="client", launch_path=exe)
        return SimpleNamespace(
            control=SimpleNamespace(config=SimpleNamespace(info=info))
        )

    parent = handle("parent.exe")
    independent = handle("account.exe")
    expander = OkNteExpander(script, config, device=parent)
    for device, expected in [(None, parent), (independent, independent)]:
        worker = AutoProxyTask(expander, user, account, device=device)
        assert (
            worker._resolve_launcher_path() == expected.control.config.info.launch_path
        )
        assert worker.game_manager._device is expected
