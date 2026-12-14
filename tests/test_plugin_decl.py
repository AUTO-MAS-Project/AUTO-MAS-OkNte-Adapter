"""Public OK-NTE plugin registration and compatibility API."""

from app.models.config.script import GeneralConfig
from auto_mas_core import (
    AutoProxyWorker,
    ScriptConfigWorker,
    ScriptViewWorker,
    TaskMode,
)
from fastapi import FastAPI

from auto_mas_oknte_adapter.auto_proxy import AutoProxyTask
from auto_mas_oknte_adapter.config import OkNteConfig, OkNtePlanConfig, OkNteUserConfig
from auto_mas_oknte_adapter.config_session import ScriptConfigTask, ScriptViewTask
from auto_mas_oknte_adapter.expander import OkNteExpander
from auto_mas_oknte_adapter.plugin import Plugin


def test_oknte_script_type_declaration():
    decl = Plugin.decl
    assert Plugin.script_type_key == "OkNte"
    assert (decl.script_type, decl.user_type, decl.plan_type, decl.expander_class) == (
        OkNteConfig,
        OkNteUserConfig,
        OkNtePlanConfig,
        OkNteExpander,
    )
    assert decl.supported_modes == (
        TaskMode.AUTO_PROXY,
        TaskMode.SCRIPT_CONFIG,
        TaskMode.SCRIPT_VIEW,
    )
    assert [(pool.key, pool.kind) for pool in decl.restore_pools] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    from auto_mas_core.adapters.script import ExecutionSessionCheckContext
    from auto_mas_core.execution_session import ExecutionSessionSpec

    child = ExecutionSessionSpec(kind="child_session")
    for elevated in (False, True):
        context = ExecutionSessionCheckContext(child, elevated)
        assert decl.execution_session_check(OkNteConfig(), context) is None
        assert (
            decl.execution_session_check(GeneralConfig(), context)
            == "unsupported_config"
        )
    assert issubclass(AutoProxyTask, AutoProxyWorker)
    assert issubclass(ScriptConfigTask, ScriptConfigWorker)
    assert issubclass(ScriptViewTask, ScriptViewWorker)


def test_plugin_routes_preserve_mcp_operation_ids():
    app = FastAPI()
    app.include_router(Plugin.api_router)
    paths = app.openapi()["paths"]
    prefix = "/api/plugin/oknte_adapter/oknte"
    assert {path for path in paths if path.startswith(prefix)} == {
        f"{prefix}/task-argument",
        f"{prefix}/configs/list",
        f"{prefix}/configs/batch-update",
        f"{prefix}/plan/configs",
        f"{prefix}/plan/save",
    }
    assert paths[f"{prefix}/configs/list"]["post"]["operationId"] == (
        "get_oknte_configs_list_api_scripts_oknte_configs_list_post"
    )
    assert paths[f"{prefix}/configs/batch-update"]["post"]["operationId"] == (
        "batch_update_oknte_configs_api_scripts_oknte_configs_batch_update_post"
    )
    assert not any(path.startswith("/api/scripts/oknte") for path in paths)
