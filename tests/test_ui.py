"""托管、账号和计划编辑器的宿主契约。"""

import json
from email import message_from_bytes
from html.parser import HTMLParser
from pathlib import Path
from shutil import copy2, copytree
from uuid import uuid4
from zipfile import ZipFile

import pytest
from app.api import plugin_router
from app.api._config_editors import config_detail_ui
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.models.schema import DeclarativeBlockOut, HostBlockOut, PluginBlockOut
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.runtime.icon import read_package_icon
from app.plugin.runtime.metadata import parse_to_plugin_meta, parse_to_plugin_record
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from packaging.requirements import Requirement

NAME = "oknte_adapter"
MODULE = "auto_mas_oknte_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = SOURCE / "src" / MODULE
PAGES = {"script", "user", "plan"}
LOCALES = ("zh-CN", "en-US", "ja-JP")
ASSETS = {
    "script-src": ["_host/panel-sdk.js", "assets/main.js"],
    "style-src": ["_host/panel-base.css", "assets/main.css"],
}


class PanelAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = {"script-src": [], "style-src": []}
        self.page = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        assert tag != "style"
        assert not any(name == "style" or name.startswith("on") for name in fields)
        if tag == "div" and fields.get("id") == "app":
            self.page = fields.get("data-page")
        if tag == "script":
            assert fields.get("type") != "module" and "crossorigin" not in fields
            assert fields["src"].startswith("./")
            if fields["src"] != "./_host/panel-sdk.js":
                assert "defer" in fields
            self.files["script-src"].append(fields["src"][2:])
        if tag == "link" and fields.get("rel") == "stylesheet":
            assert fields["href"].startswith("./")
            self.files["style-src"].append(fields["href"][2:])


def frontend_mount():
    manifest = json.loads((PACKAGE / "ui/manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == {
        page: {"web": {"entry": f"{page}.html", "panelApi": 1}} for page in PAGES
    }
    assert manifest["bindings"] == [
        {"surface": "plan", "planType": "OkNtePlanConfig", "page": "plan"}
    ]
    gate = CallGate()
    frontend = MountedFrontend.load(
        PACKAGE, NAME, "OkNte", "OkNtePlanConfig", gate, block_pages=PAGES
    )
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == PAGES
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
async def test_built_panels_served_under_host_csp(monkeypatch, tmp_path):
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
            response = await client.get(f"{root}/{page}.html")
            assert response.status_code == 200
            policy = dict(
                directive.split(" ", 1)
                for directive in response.headers["Content-Security-Policy"].split("; ")
            )
            assert policy["default-src"] == "'none'"
            assert policy["sandbox"] == "allow-scripts allow-forms"
            parser = PanelAssets()
            parser.feed(response.text)
            assert parser.page == page
            assert parser.files == ASSETS
            for directive, mime in (
                ("script-src", "text/javascript"),
                ("style-src", "text/css"),
            ):
                assert "'unsafe-inline'" not in policy[directive].split()
                for path in parser.files[directive]:
                    url = f"http://test{root}/{path}"
                    assert url in policy[directive].split()
                    asset = await client.get(url)
                    assert asset.status_code == 200
                    assert asset.headers["Content-Type"].startswith(mime)


@pytest.mark.asyncio
async def test_i18n_catalogs_load_with_identical_nonempty_keys(tmp_path):
    catalogs = [
        json.loads((PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in LOCALES
    ]
    assert catalogs[0].keys() == catalogs[1].keys() == catalogs[2].keys()
    for catalog in catalogs:
        assert all(
            key.startswith(f"plugins.{NAME}.")
            and isinstance(value, str)
            and value.strip()
            for key, value in catalog.items()
        )
    for filename in ("zh_CN.json", "en.json", "ja.json"):
        (tmp_path / filename).write_text('{"core.test": "host"}', encoding="utf-8")
    manager = I18nManager(tmp_path)
    manager.set_package_roots({NAME: PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        namespace = messages["plugins"][NAME]
        assert namespace["panel"]["user"]["task"]
        assert namespace["config"]["Info"]["Base"]["options"].keys() == {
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
    _, script_docs = await Config.get_script(str(script.uid))
    _, user_docs = await Config.get_user(str(script.uid), str(user.uid))
    _, plan_docs = await Config.get_plan(str(plan.uid))
    script_mount = frontend.surface_mount(name=NAME, page="script")
    user_mount = frontend.surface_mount(name=NAME, page="user")
    plan_mount = frontend.surface_mount(name=NAME, page="plan")
    assert config_detail_ui(script, script_docs).blocks == [
        PluginBlockOut(
            pageId="script",
            fallbackGroups=["Info", "Game", "Run", "Script"],
            mount=script_mount,
        ),
        HostBlockOut(name="game_binding"),
        HostBlockOut(name="native_session"),
    ]
    user_ui = config_detail_ui(user, user_docs)
    assert user_ui.blocks == [
        HostBlockOut(name="config_restore"),
        HostBlockOut(name="native_session"),
        DeclarativeBlockOut(groups=["Info"]),
        PluginBlockOut(pageId="user", fallbackGroups=["Task"], mount=user_mount),
        DeclarativeBlockOut(groups=["Notify"]),
        HostBlockOut(name="webhooks"),
    ]
    assert user_ui.nativeSession == "config"
    plan_ui = config_detail_ui(plan, plan_docs)
    assert plan_ui.frontendSurfaces["plan"] == plan_mount
    assert plan_ui.blocks == [
        DeclarativeBlockOut(groups=["Info"]),
        PluginBlockOut(
            pageId="plan",
            fallbackGroups=[
                "ALL",
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
                *(f"Day{i}" for i in range(1, 32)),
            ],
            mount=plan_mount,
        ),
    ]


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
        assert set(market_meta.info.display_name_i18n) == {"zh_CN", "en", "ja"}
        assert set(market_meta.info.description_i18n) == {"zh_CN", "en", "ja"}
        assert set(market_meta.info.tags_i18n) == {"zh_CN", "en", "ja"}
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
        assert not core_requirements[0].specifier.contains("5.10.0b1")
        assert core_requirements[0].specifier.contains("5.10.0b2")
        required = {
            f"{MODULE}/ui/manifest.json",
            *(f"{MODULE}/ui/{page}.html" for page in PAGES),
            *(
                f"{MODULE}/ui/{asset}"
                for asset in ("assets/main.js", "assets/main.css")
            ),
            *(f"{MODULE}/i18n/{locale}.json" for locale in LOCALES),
        }
        assets = {
            path.relative_to(PACKAGE.parent).as_posix()
            for folder in ("ui", "i18n")
            for path in (PACKAGE / folder).rglob("*")
            if path.is_file()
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
