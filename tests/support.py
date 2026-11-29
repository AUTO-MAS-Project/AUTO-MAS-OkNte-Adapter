"""Build real configuration and task trees for the migrated behavior tests."""

from app.config import NodeState, config_manager
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from auto_mas_core import TaskMode

from auto_mas_oknte_adapter.expander import OkNteExpander


async def activate_config(config):
    if config.activation_state == NodeState.INACTIVE:
        await config.activate()
    await config_manager.flush()
    return config


async def create_runtime_tree(
    *, script_id="script", user_id="user", mode=TaskMode.AUTO_PROXY
):
    root = TaskItem(info={"mode": mode})
    await root.activate()
    sid = root.scripts.add(
        TaskScriptItem, payload={"info": {"script_id": script_id, "name": "Script"}}
    )
    await root.scripts.commit()
    script = root.scripts[sid]
    uid = script.users.add(
        TaskUserItem, payload={"info": {"user_id": user_id, "name": "User"}}
    )
    await script.users.commit()
    await root.set_current_index(0)
    return root, script, script.users[uid]


def build_worker(worker_type, script, user, config, account, *, game=None):
    expander = OkNteExpander(script, config)
    expander.game_manager = game
    return worker_type(expander, user, account)
