"""托管、账号和计划编辑器的宿主契约。"""

import json
import os
import tomllib
from email import message_from_bytes
from pathlib import Path
from shutil import copy2, copytree
from uuid import uuid4
from zipfile import ZipFile

import pytest
from app.api import plugin_router
from app.api._config_editors import config_editor_context
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.runtime.icon import read_package_icon
from app.plugin.runtime.metadata import parse_to_plugin_meta, parse_to_plugin_record
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from packaging.requirements import Requirement

import auto_mas_oknte_adapter

NAME = "oknte_adapter"
MODULE = "auto_mas_oknte_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(auto_mas_oknte_adapter.__file__).resolve().parent
PAGES = {"script", "user", "plan"}
LOCALES = ("zh-CN", "zh-TW", "en-US", "ja-JP", "de-DE", "sv-SE")


def frontend_mount():
    manifest = json.loads((PACKAGE / "ui/manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == {
        page: {
            "web": {
                "entry": f"{page}.js",
                "panelApi": 2,
                "styles": [f"{page}.css"],
            }
        }
        for page in PAGES
    }
    assert manifest["bindings"] == [
        {"surface": "script", "scriptType": "OkNte", "page": "script"},
        {"surface": "user", "scriptType": "OkNte", "page": "user"},
        {"surface": "plan", "planType": "OkNtePlanConfig", "page": "plan"},
    ]
    gate = CallGate()
    frontend = MountedFrontend.load(PACKAGE, NAME, "OkNte", "OkNtePlanConfig", gate)
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == frozenset()
    assert [
        (binding.surface, binding.scriptType, binding.planType, binding.page)
        for binding in frontend.bindings
    ] == [
        ("script", "OkNte", None, "script"),
        ("user", "OkNte", None, "user"),
        ("plan", None, "OkNtePlanConfig", "plan"),
    ]
    return frontend


async def register_enabled_plugin(monkeypatch):
    registry = PluginRegistryCollection.build()
    await registry.activate()
    record_id = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    return registry[record_id]


@pytest.mark.asyncio
async def test_built_panels_served_for_native_mount(monkeypatch):
    frontend = frontend_mount()
    await register_enabled_plugin(monkeypatch)
    app = FastAPI()
    app.include_router(plugin_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(NAME, [], frontend=frontend, gate=frontend.gate)
    root = f"/api/plugin/{NAME}/ui/{frontend.revision}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        for page in sorted(PAGES):
            page_info = frontend.pages[page]["web"]
            assert page_info.panelApi == 2
            assert page_info.entry == f"{page}.js"
            assert page_info.styles == [f"{page}.css"]

            js_resp = await client.get(f"{root}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert js_resp.headers["X-Content-Type-Options"] == "nosniff"
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{root}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")
            assert css_resp.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.asyncio
async def test_i18n_catalogs_load_with_identical_nonempty_keys(tmp_path):
    catalogs = [
        json.loads((PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in LOCALES
    ]
    assert all(catalog.keys() == catalogs[0].keys() for catalog in catalogs[1:])
    for catalog in catalogs:
        assert all(
            key.startswith(f"plugins.{NAME}.")
            and isinstance(value, str)
            and value.strip()
            for key, value in catalog.items()
        )
    for filename in (
        "zh_CN.json",
        "zh_TW.json",
        "en.json",
        "ja.json",
        "de_DE.json",
        "sv_SE.json",
    ):
        (tmp_path / filename).write_text('{"core.test": "host"}', encoding="utf-8")
    manager = I18nManager(tmp_path)
    manager.set_package_roots({NAME: PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        namespace = messages["plugins"][NAME]
        assert namespace["panel"]["user"]["task"]
        assert namespace["config"]["info"]["mode"]["options"].keys() == {
            "shared",
            "independent",
            "native",
        }


@pytest.fixture
async def editor(monkeypatch, isolated_host):
    from auto_mas_oknte_adapter.config import OkNteConfig, OkNtePlanConfig
    from auto_mas_oknte_adapter.plugin import Plugin as Adapter

    config = isolated_host
    scripts = ConfigCollection.build([OkNteConfig])
    plans = ConfigCollection.build([OkNtePlanConfig])
    await scripts.activate()
    await plans.activate()
    record = await register_enabled_plugin(monkeypatch)
    adapter = Adapter()
    record._plugin_cls = Adapter
    record._plugin = adapter
    monkeypatch.setattr(config, "ScriptConfig", scripts)
    monkeypatch.setattr(config, "PlanConfig", plans)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "PlanConfig", plans)
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    await adapter.pre_enable()
    frontend = frontend_mount()
    monkeypatch.setitem(Plugin._calls, record.uid, frontend.gate)
    app = FastAPI()
    app.include_router(plugin_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(
        NAME, [], router=Adapter.api_router, frontend=frontend, gate=frontend.gate
    )

    script_id, script = await config.add_script("OkNte")
    user_id, user = await config.add_user(str(script_id))
    plan_id, plan = await config.add_plan("OkNtePlanConfig")
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, frontend, script, user, plan
    finally:
        await adapter.on_disable()


@pytest.mark.asyncio
async def test_three_editor_blocks_and_restore_targets(editor):
    _, frontend, script, user, plan = editor
    script_mount = frontend.surface_mount(name=NAME, page="script")
    user_mount = frontend.surface_mount(name=NAME, page="user")
    plan_mount = frontend.surface_mount(name=NAME, page="plan")
    script_ui = config_editor_context(script)
    assert script_ui.blocks is None
    assert script_ui.frontendSurfaces == {"script": script_mount}
    user_ui = config_editor_context(user)
    assert user_ui.blocks is None
    assert user_ui.frontendSurfaces == {"user": user_mount}
    assert "ScriptConfig" in user.info.supported_modes
    assert all(
        hint["field"] != "edit_native"
        for hint in user._get_ui_hints().get("action", [])
    )
    plan_ui = config_editor_context(plan)
    assert plan_ui.blocks is None
    assert plan_ui.frontendSurfaces == {"plan": plan_mount}


def editor_headers(frontend, page):
    return {
        "X-Plugin-Ui-Provider": NAME,
        "X-Plugin-Ui-Activation": frontend.activation_id,
        "X-Plugin-Ui-Page": page,
    }


ROUTES = [
    ("PUT", "script", "/root", {"rootPath": "unused"}),
    ("POST", "user", "/task-preview", {"taskIndex": 2}),
    ("POST", "user", "/configs/list", None),
    ("PUT", "user", "/configs", {"configs": {}}),
    ("GET", "user", "/plans", None),
    ("GET", "plan", "", None),
    ("GET", "plan", "/slots/Monday", None),
    ("PUT", "plan", "/slots/Monday", {"configs": {}}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "page", "suffix", "body"), ROUTES)
async def test_every_panel_endpoint_checks_scope_activation_and_target(
    editor, method, page, suffix, body
):
    client, frontend, script, user, plan = editor
    targets = {
        "script": str(script.uid),
        "user": f"{script.uid}/{user.uid}",
        "plan": str(plan.uid),
    }
    target = targets[page]
    url = f"/api/plugin/{NAME}/editor/{page}/{target}{suffix}"
    headers = editor_headers(frontend, page)
    wrong_scope = {**headers, "X-Plugin-Ui-Page": "different"}
    stale = {**headers, "X-Plugin-Ui-Activation": "stale"}
    missing_uid = str(uuid4())
    missing_target = f"{script.uid}/{missing_uid}" if page == "user" else missing_uid
    missing_url = f"/api/plugin/{NAME}/editor/{page}/{missing_target}{suffix}"

    for expected, path, scope in (
        (403, url, wrong_scope),
        (403, url, {**headers, "X-Plugin-Ui-Provider": "different"}),
        (409, url, stale),
        (404, missing_url, headers),
    ):
        response = await client.request(method, path, headers=scope, json=body)
        assert response.status_code == expected, response.text
        assert response.json()["detail"]["code"] == expected


@pytest.mark.asyncio
async def test_panel_root_task_native_config_and_plan_overrides(editor, tmp_path):
    from auto_mas_oknte_adapter.config_schema import DAILY_ROUTINE_CONFIGS_FILE

    client, frontend, script, user, plan = editor
    prefix = f"/api/plugin/{NAME}/editor"
    root = tmp_path / "OK-NTE"
    root.mkdir()
    (root / "ok-nte.exe").touch()
    (root / "_internal").mkdir()
    native = root / "configs"
    native.mkdir()
    filename = DAILY_ROUTINE_CONFIGS_FILE
    base = {"daily_anomaly": {"目标消耗体力": 150, "循环模式": "停用"}}
    (native / filename).write_text(json.dumps(base), encoding="utf-8")
    root_url = f"{prefix}/script/{script.uid}/root"
    script_headers = editor_headers(frontend, "script")
    ticket = await script.lock_s()
    try:
        expected = await client.put(
            root_url, headers=script_headers, json={"rootPath": str(root)}
        )
        assert expected.status_code == 409, expected.text
    finally:
        await script.unlock(ticket)
    response = await client.put(
        root_url, headers=script_headers, json={"rootPath": str(root)}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "rootPath": str(root),
        "scriptPath": str(root / "ok-nte.exe"),
        "configPath": str(native),
        "logPath": str(root / "logs" / "ok-script.log"),
        "configPathMode": "Folder",
    }
    assert script.Info.RootPath == root
    assert script.Script.ConfigPath == native
    assert script.Script.ConfigPathMode == "Folder"

    user_url = f"{prefix}/user/{script.uid}/{user.uid}"
    user_headers = editor_headers(frontend, "user")
    for exit_on_finish in (True, False):
        response = await client.post(
            f"{user_url}/task-preview",
            headers=user_headers,
            json={"taskIndex": 19, "exitOnFinish": exit_on_finish},
        )
        assert response.status_code == 200, response.text
        assert response.json()["argv"] == ["-t", "CinemaDateTask"] + (
            ["-e"] if exit_on_finish else []
        )
    response = await client.post(f"{user_url}/configs/list", headers=user_headers)
    assert response.status_code == 200, response.text
    listed = response.json()
    assert isinstance(listed["warnings"], list)
    assert isinstance(listed["optionLabels"], dict)
    patch = {"daily_anomaly": {"目标消耗体力": 120}}
    response = await client.put(
        f"{user_url}/configs", headers=user_headers, json={"configs": {filename: patch}}
    )
    assert response.status_code == 200, response.text
    assert response.json()["updatedFiles"] == [filename]
    saved = json.loads(
        (Path(listed["configPath"]) / filename).read_text(encoding="utf-8")
    )
    assert saved["daily_anomaly"]["目标消耗体力"] == 120
    assert json.loads((native / filename).read_text(encoding="utf-8")) == base

    await Config.update_user(
        str(script.uid), str(user.uid), {"Info": {"PlanMode": str(plan.uid)}}
    )
    plan_url = f"{prefix}/plan/{plan.uid}"
    plan_headers = editor_headers(frontend, "plan")
    response = await client.get(plan_url, headers=plan_headers)
    assert response.status_code == 200, response.text
    overview = response.json()
    assert overview["mode"] == "Weekly"
    assert len(overview["slots"]) == 7 and overview["currentSlot"] in overview["slots"]
    slot_url = f"{plan_url}/slots/{overview['currentSlot']}"
    response = await client.get(slot_url, headers=plan_headers)
    assert response.status_code == 200, response.text
    assert response.json()["referenceScriptId"] == str(script.uid)

    for overrides, stamina in (({filename: patch}, 120), ({}, 150)):
        response = await client.put(
            slot_url, headers=plan_headers, json={"configs": overrides}
        )
        assert response.status_code == 200, response.text
        assert response.json()["configs"] == overrides
        response = await client.get(slot_url, headers=plan_headers)
        assert response.status_code == 200, response.text
        file = next(
            file for file in response.json()["files"] if file["filename"] == filename
        )
        assert file["baseData"] == base
        assert file["overrides"] == overrides.get(filename, {})
        assert file["currentData"]["daily_anomaly"]["目标消耗体力"] == stamina

    for mode, slots in (("ALL", ["ALL"]), ("Rotate", ["Day1", "Day2", "Day3"])):
        await Config.update_plan(
            str(plan.uid), {"Info": {"Mode": mode, "RotateDays": 3}}
        )
        response = await client.get(plan_url, headers=plan_headers)
        assert response.status_code == 200, response.text
        assert response.json()["slots"] == slots
        assert response.json()["currentSlot"] in slots


@pytest.mark.asyncio
async def test_panel_returns_partial_save_details(editor, monkeypatch, tmp_path):
    from auto_mas_oknte_adapter import api_service
    from auto_mas_oknte_adapter.config_schema import (
        DAILY_ROUTINE_CONFIGS_FILE,
        DAILY_ROUTINE_TASK_FILE,
    )

    client, frontend, script, user, _ = editor
    native = tmp_path / "native"
    native.mkdir()
    first, second = DAILY_ROUTINE_CONFIGS_FILE, DAILY_ROUTINE_TASK_FILE
    for filename in (first, second):
        (native / filename).write_text("{}", encoding="utf-8")
    await Config.update_script(str(script.uid), {"Script": {"ConfigPath": str(native)}})

    real_write = api_service.write_oknte_config_data

    def write(path, data):
        if path.name == second:
            raise OSError("simulated file write failure")
        real_write(path, data)

    monkeypatch.setattr(api_service, "write_oknte_config_data", write)
    url = f"/api/plugin/{NAME}/editor/user/{script.uid}/{user.uid}/configs"
    response = await client.put(
        url,
        headers=editor_headers(frontend, "user"),
        json={"configs": {first: {"daily_anomaly": {"目标消耗体力": 120}}, second: {}}},
    )
    assert response.status_code == 500, response.text
    detail = response.json()["detail"]
    assert detail["code"] == 500
    assert detail["updatedFiles"] == [first]
    assert "simulated file write failure" in detail["message"]


def test_wheel_contains_ui_locales_and_icon(monkeypatch, tmp_path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        checkout = tmp_path / "sources"
        checkout.mkdir()
        for filename in ("pyproject.toml", "README.md", "LICENSE"):
            copy2(SOURCE / filename, checkout)
        copytree(PACKAGE, checkout / "src" / MODULE)
        monkeypatch.chdir(checkout)
        wheel = tmp_path / build_wheel(str(tmp_path))
    with ZipFile(wheel) as archive:
        metadata = next(
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        )
        metadata_msg = message_from_bytes(archive.read(metadata))
        market_meta = parse_to_plugin_meta(metadata_msg)
        assert market_meta is not None
        assert set(market_meta.info.display_name_i18n) == {
            "zh_CN",
            "zh_TW",
            "en",
            "ja",
            "de_DE",
            "sv_SE",
        }
        assert set(market_meta.info.description_i18n) == {
            "zh_CN",
            "zh_TW",
            "en",
            "ja",
            "de_DE",
            "sv_SE",
        }
        assert set(market_meta.info.tags_i18n) == {
            "zh_CN",
            "zh_TW",
            "en",
            "ja",
            "de_DE",
            "sv_SE",
        }
        record = parse_to_plugin_record(
            metadata_msg,
            import_name=MODULE,
            source="installed",
        )
        assert record is not None and record.info.plugin_name == NAME
        core_requirements = [
            requirement
            for item in record.info.requires_dist
            if (requirement := Requirement(item)).name == "auto-mas-core"
        ]
        assert len(core_requirements) == 1
        project = tomllib.loads((SOURCE / "pyproject.toml").read_text("utf-8"))[
            "project"
        ]
        [declared] = [
            dependency
            for dependency in map(Requirement, project["dependencies"])
            if dependency.name == "auto-mas-core"
        ]
        assert core_requirements[0] == declared
        required = {
            f"{MODULE}/auto_mas_icon.png",
            f"{MODULE}/ui/manifest.json",
            *(f"{MODULE}/ui/{page}.js" for page in PAGES),
            *(f"{MODULE}/ui/{page}.css" for page in PAGES),
            *(f"{MODULE}/i18n/{locale}.json" for locale in LOCALES),
        }
        assets = {
            f"{MODULE}/auto_mas_icon.png",
            *(
                path.relative_to(PACKAGE.parent).as_posix()
                for folder in ("ui", "i18n")
                for path in (PACKAGE / folder).rglob("*")
                if path.is_file()
            ),
        }
        assert required <= assets <= set(archive.namelist())
        for asset in assets:
            assert archive.read(asset) == (PACKAGE.parent / asset).read_bytes()

        installed = tmp_path / "installed"
        archive.extract(f"{MODULE}/auto_mas_icon.png", installed)
        assert read_package_icon(installed / MODULE) is not None


@pytest.mark.asyncio
async def test_account_panel_reads_and_syncs_plugin_configs_once(
    editor, tmp_path, monkeypatch
):
    from auto_mas_oknte_adapter import api_service

    client, frontend, script, user, _ = editor
    root = tmp_path / "OK-NTE third party probe"
    root.mkdir()
    (root / "ok-nte.exe").touch()
    (root / "_internal").mkdir()
    native = root / "configs"
    native.mkdir()
    plug = root / "ok_tasks" / "ExamplePlugin"
    plug.mkdir(parents=True)
    (plug / "manifest.json").write_text(
        json.dumps(
            {"script_name": "Sample Plugin", "tasks": [["task.py", "SampleTask"]]}
        ),
        encoding="utf-8",
    )
    source = plug / "task.py"
    source.write_text(
        'raise RuntimeError("must not be executed")\n'
        "class SampleTask(BaseTask):\n"
        '    name = "Sample task"\n'
        '    default_config = {"enabled": True, "threshold": 7}\n',
        encoding="utf-8",
    )
    original = native / "SampleTask.json"
    original.write_text('{"threshold":9}', encoding="utf-8")
    response = await client.put(
        f"/api/plugin/{NAME}/editor/script/{script.uid}/root",
        headers=editor_headers(frontend, "script"),
        json={"rootPath": str(root)},
    )
    assert response.status_code == 200, response.text
    attempts = []
    real = api_service.ensure_quick_config_dir_with_sync

    def tracker(*a, **kw):
        attempts.append(1)
        return real(*a, **kw)

    monkeypatch.setattr(api_service, "ensure_quick_config_dir_with_sync", tracker)
    url = f"/api/plugin/{NAME}/editor/user/{script.uid}/{user.uid}"
    headers = editor_headers(frontend, "user")
    response = await client.post(f"{url}/configs/list", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    row = next(x for x in data["files"] if x["filename"] == "SampleTask.json")
    assert row["source"]["metadataSource"] == "ast" and row["editable"], row
    values = {x["name"]: x["value"] for x in row["fields"]}
    assert values == {"enabled": True, "threshold": 9}, values
    assert len(attempts) == 1, attempts

    panel = Path(data["configPath"]) / "SampleTask.json"
    panel.write_text("{broken fixture", encoding="utf-8")
    response = await client.post(f"{url}/configs/list", headers=headers)
    assert response.status_code == 200, response.text
    row = next(
        x for x in response.json()["files"] if x["filename"] == "SampleTask.json"
    )
    assert row["parseError"] and not row["editable"], row
    response = await client.put(
        f"{url}/configs",
        headers=headers,
        json={"configs": {"SampleTask.json": {"threshold": 20}}},
    )
    assert response.status_code == 422, response.text
    assert panel.read_text(encoding="utf-8") == "{broken fixture"
    assert original.read_text(encoding="utf-8") == '{"threshold":9}'
