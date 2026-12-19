"""Static discovery and account configuration safety through adapter APIs."""

import json
from pathlib import Path

import pytest
from app.config import ConfigCollection
from app.core import Config

from auto_mas_oknte_adapter import api_service
from auto_mas_oknte_adapter.config import OkNteConfig, OkNteUserConfig
from auto_mas_oknte_adapter.config_schema import (
    DAILY_ROUTINE_CONFIGS_FILE,
    DAILY_ROUTINE_TASK_FILE,
    PLUGIN_CONFIG_GROUP,
    UNCLASSIFIED_CONFIG_GROUP,
    get_all_config_info,
)
from auto_mas_oknte_adapter.config_sync import (
    UnsafeConfigPathError,
    prepare_config_directory,
    safe_config_file_path,
    sync_quick_config,
)
from auto_mas_oknte_adapter.plugin_configs import (
    build_plugin_fields,
    discover_plugin_configs,
)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def installed_plugin(tmp_path):
    runtime = tmp_path / "installed"
    plugin = runtime / "ok_tasks" / "sample"
    plugin.mkdir(parents=True)
    native = runtime / "configs"
    native.mkdir()
    write_json(
        plugin / "manifest.json",
        {"script_name": "Sample Plugin", "tasks": [["task.py", "SampleTask"]]},
    )
    source = plugin / "task.py"
    source.write_text(
        'raise RuntimeError("Discovery must not import the source")\n'
        "class SampleTask(BaseTask):\n"
        '    name = "Sample task"\n'
        '    default_config = {"enabled": True, "threshold": 7, "nested": {"text": "x"}}\n',
        encoding="utf-8",
    )
    return runtime, native, source


def test_static_plugin_discovery_adds_plugin_group_and_nested_fields(installed_plugin):
    runtime, native, _ = installed_plugin
    write_json(native / "AutoBidAuctionTask.json", {"loops": 0})
    catalog = discover_plugin_configs(runtime_root=runtime, native_config_dir=native)
    entry = catalog.get_entry("SampleTask.json")
    assert entry is not None and entry.editable
    assert entry.to_source_dict()["metadataSource"] == "ast"

    all_info = get_all_config_info(catalog)
    file = next(item for item in all_info if item["filename"] == entry.filename)
    assert file["group"] == PLUGIN_CONFIG_GROUP

    unclassified = next(
        item for item in all_info if item["filename"] == "AutoBidAuctionTask.json"
    )
    assert unclassified["group"] == UNCLASSIFIED_CONFIG_GROUP
    assert unclassified["source"]["kind"] == "unclassified"
    assert all_info.index(file) < all_info.index(unclassified)

    fields = {
        field["name"]: field
        for field in build_plugin_fields(
            filename=entry.filename,
            data={"threshold": 9},
            catalog=catalog,
            option_labels={},
        )
    }
    assert fields["enabled"]["value"] is True
    assert fields["threshold"]["value"] == 9
    assert fields["nested"]["children"][0]["value"] == "x"


def test_restricted_sources_and_unreadable_directories_degrade(
    installed_plugin, monkeypatch
):
    import os

    runtime, native, source = installed_plugin
    write_json(native / "Loose.json", {"value": 1})
    real_open, real_scandir = Path.open, os.scandir

    def deny_source(path, *args, **kwargs):
        if path == source:
            raise PermissionError("denied by fixture")
        return real_open(path, *args, **kwargs)

    def deny_directory(path):
        if Path(path) == runtime / "ok_import":
            raise PermissionError("denied by fixture")
        return real_scandir(path)

    (runtime / "ok_import").mkdir()
    monkeypatch.setattr(Path, "open", deny_source)
    monkeypatch.setattr(os, "scandir", deny_directory)
    catalog = discover_plugin_configs(runtime_root=runtime, native_config_dir=native)
    restricted = catalog.get_entry("SampleTask.json")
    assert restricted.status == "restricted"
    assert not restricted.editable
    assert catalog.get_entry("Loose.json").to_source_dict()["metadataSource"] == "json"
    assert any("ok_import" in warning for warning in catalog.warnings)
    assert any("task.py" in warning for warning in catalog.warnings)


def test_sync_respects_whitelist_and_preserves_corrupt_panel_files(
    installed_plugin, tmp_path
):
    runtime, native, _ = installed_plugin
    quick = tmp_path / "quick"
    quick.mkdir()
    write_json(native / "SampleTask.json", {"threshold": 9, "_token": "native"})
    (native / DAILY_ROUTINE_CONFIGS_FILE).write_text("{}", encoding="utf-8")
    corrupted = quick / DAILY_ROUTINE_CONFIGS_FILE
    corrupted.write_text("{broken", encoding="utf-8")
    write_json(quick / "QuickOnly.json", {"untrusted": True})

    catalog = discover_plugin_configs(
        runtime_root=runtime, native_config_dir=native, existing_quick_dir=quick
    )
    sync_result = sync_quick_config(quick_dir=quick, native_dir=native, catalog=catalog)
    assert DAILY_ROUTINE_CONFIGS_FILE in sync_result.corrupted_files
    assert corrupted.read_text(encoding="utf-8") == "{broken"
    sample = quick / "SampleTask.json"
    assert json.loads(sample.read_text(encoding="utf-8"))["threshold"] == 9
    write_json(sample, {"threshold": 11})

    staged = tmp_path / "staged"
    prepare_config_directory(
        native_baseline=native,
        base_dir=None,
        quick_dir=quick,
        catalog=catalog,
        destination=staged,
    )
    assert not (staged / "QuickOnly.json").exists()
    assert json.loads((staged / sample.name).read_text(encoding="utf-8")) == {
        "threshold": 11,
        "_token": "native",
    }
    assert (
        json.loads((native / sample.name).read_text(encoding="utf-8"))["threshold"] == 9
    )
    with pytest.raises(UnsafeConfigPathError):
        safe_config_file_path(quick, "../outside.json")


@pytest.mark.asyncio
async def test_batch_prevalidates_before_writing_and_reports_committed_files(
    tmp_path, monkeypatch
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "ok-nte.exe").touch()
    (runtime / "_internal").mkdir()
    native = runtime / "configs"
    native.mkdir()
    first, second = DAILY_ROUTINE_CONFIGS_FILE, DAILY_ROUTINE_TASK_FILE
    write_json(native / first, {"daily_anomaly": {"Target": 120}})
    write_json(native / second, {"Routine Items": []})
    scripts = ConfigCollection.build([OkNteConfig])
    await scripts.activate()
    sid = scripts.add(
        OkNteConfig,
        payload={"Info": {"RootPath": runtime}, "Script": {"ConfigPath": native}},
    )
    await scripts.commit()
    users = scripts[sid].users
    uid = users.add(OkNteUserConfig)
    await users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)

    _, _, quick = api_service.list_configs(str(sid), str(uid))
    original = (quick / first).read_bytes()
    patch = {first: {"daily_anomaly": {"Target": 180}}}
    with pytest.raises(ValueError):
        api_service.save_configs(
            str(sid), str(uid), configs={**patch, "Unknown.json": {"value": 1}}
        )
    assert (quick / first).read_bytes() == original

    real_write = api_service.write_oknte_config_data

    def fail_second(path, data):
        if path.name == second:
            raise OSError("simulated storage failure")
        real_write(path, data)

    monkeypatch.setattr(api_service, "write_oknte_config_data", fail_second)
    before_second = (quick / second).read_bytes()
    with pytest.raises(api_service.PartialConfigSaveError) as error:
        api_service.save_configs(
            str(sid), str(uid), configs={**patch, second: {"Routine Items": []}}
        )
    assert error.value.updated_files == [first]
    assert (
        json.loads((quick / first).read_text(encoding="utf-8"))["daily_anomaly"][
            "Target"
        ]
        == 180
    )
    assert (quick / second).read_bytes() == before_second


def test_plugin_static_discovery_unwraps_tr_and_reads_name_constant(tmp_path):
    runtime = tmp_path / "installed"
    plugin = runtime / "ok_tasks" / "i18n_demo"
    plugin.mkdir(parents=True)
    native = runtime / "configs"
    native.mkdir()
    write_json(
        plugin / "manifest.json",
        {
            "script_name": "Demo Pack",
            "tasks": [
                ["tasks.py", "TranslatedTask"],
                ["tasks.py", "ConstNameTask"],
            ],
        },
    )
    (plugin / "tasks.py").write_text(
        "class TranslatedTask(BaseTask):\n"
        "    def __init__(self, *args, **kwargs):\n"
        '        self.name = self.tr("Custom Plugin Task")\n'
        '        self.default_config = {"enabled": True}\n'
        '        self.config_description = {"enabled": self.tr("Enable task")}\n'
        "\n"
        "class ConstNameTask(BaseTask):\n"
        '    NAME = "常量命名任务"\n'
        '    default_config = {"count": 1}\n',
        encoding="utf-8",
    )

    catalog = discover_plugin_configs(runtime_root=runtime, native_config_dir=native)
    translated = catalog.get_entry("TranslatedTask.json")
    const_named = catalog.get_entry("ConstNameTask.json")
    assert translated is not None
    assert const_named is not None

    labels = {
        "Custom Plugin Task": "自定义插件任务",
        "Enable task": "启用任务",
    }
    assert translated.display_name == "Custom Plugin Task"
    assert translated.translated_display_name(labels) == "自定义插件任务"
    assert translated.translated_display_name({}) == "Custom Plugin Task"
    assert const_named.translated_display_name(labels) == "常量命名任务"

    fields = build_plugin_fields(
        filename=translated.filename,
        data={"enabled": True},
        catalog=catalog,
        option_labels=labels,
    )
    assert fields[0]["description"] == "启用任务"


@pytest.mark.asyncio
async def test_file_mode_unclassified_config_uses_oknte_translation(
    tmp_path, monkeypatch
):
    runtime = tmp_path / "runtime"
    lc_messages = runtime / "i18n" / "zh_CN" / "LC_MESSAGES"
    lc_messages.mkdir(parents=True)
    (lc_messages / "ok.po").write_text(
        'msgid "LoosePluginTask"\nmsgstr "松散插件任务"\n',
        encoding="utf-8",
    )
    config_file = tmp_path / "external" / "LoosePluginTask.json"
    config_file.parent.mkdir(parents=True)
    write_json(config_file, {"flag": True})

    scripts = ConfigCollection.build([OkNteConfig])
    await scripts.activate()
    sid = scripts.add(
        OkNteConfig,
        payload={
            "Info": {"RootPath": runtime},
            "Script": {"ConfigPath": config_file, "ConfigPathMode": "File"},
        },
    )
    await scripts.commit()
    users = scripts[sid].users
    uid = users.add(OkNteUserConfig)
    await users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)

    files, _, _ = api_service.list_configs(str(sid), str(uid))
    assert len(files) == 1
    assert files[0]["filename"] == "LoosePluginTask.json"
    assert files[0]["displayName"] == "松散插件任务"
    assert files[0]["group"] == UNCLASSIFIED_CONFIG_GROUP
    assert files[0]["source"]["kind"] == "unclassified"


@pytest.mark.asyncio
async def test_file_mode_registered_builtin_keeps_builtin_group_and_source(
    tmp_path, monkeypatch
):
    root = tmp_path / "oknte-install"
    working = root / "data" / "apps" / "ok-nte" / "working"
    (working / "src").mkdir(parents=True)
    (working / "src" / "config.py").write_text(
        'config = {"global_configs": ["FreshConfig"]}\n',
        encoding="utf-8",
    )
    dynamic_file = tmp_path / "external" / "freshconfig.json"
    dynamic_file.parent.mkdir(parents=True)
    write_json(dynamic_file, {"enabled": True})

    static_file = tmp_path / "external" / "fishingtask.json"
    write_json(static_file, {"控条模式": "长按"})

    scripts = ConfigCollection.build([OkNteConfig])
    await scripts.activate()
    sid_dyn = scripts.add(
        OkNteConfig,
        payload={
            "Info": {"RootPath": root},
            "Script": {"ConfigPath": dynamic_file, "ConfigPathMode": "File"},
        },
    )
    sid_static = scripts.add(
        OkNteConfig,
        payload={
            "Info": {"RootPath": root},
            "Script": {"ConfigPath": static_file, "ConfigPathMode": "File"},
        },
    )
    await scripts.commit()
    uid_dyn = scripts[sid_dyn].users.add(OkNteUserConfig)
    await scripts[sid_dyn].users.commit()
    uid_static = scripts[sid_static].users.add(OkNteUserConfig)
    await scripts[sid_static].users.commit()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)

    dyn_files, _, _ = api_service.list_configs(str(sid_dyn), str(uid_dyn))
    assert len(dyn_files) == 1
    assert dyn_files[0]["group"] == "全局配置"
    assert dyn_files[0]["source"]["kind"] == "builtin"
    assert dyn_files[0]["source"]["status"] == "verified"

    static_files, _, _ = api_service.list_configs(str(sid_static), str(uid_static))
    assert len(static_files) == 1
    assert static_files[0]["group"] == "任务配置"
    assert static_files[0]["displayName"] == "自动钓鱼"
    assert static_files[0]["taskIndex"] == 3
    assert static_files[0]["source"]["kind"] == "builtin"


def test_plugin_and_unclassified_groups_for_conflict_restricted_and_unavailable(
    tmp_path, monkeypatch
):
    runtime = tmp_path / "runtime"
    native = runtime / "configs"
    quick = tmp_path / "quick"
    native.mkdir(parents=True)
    quick.mkdir(parents=True)

    # 两个插件声明同名配置 -> 插件归属冲突（仍属「插件配置」，不可编辑/部署）
    for folder_name in ("plug_a", "plug_b"):
        plug = runtime / "ok_import" / folder_name
        plug.mkdir(parents=True)
        write_json(
            plug / "manifest.json",
            {"script_name": folder_name, "tasks": [["task.py", "SharedTask"]]},
        )
        (plug / "task.py").write_text(
            'class SharedTask(BaseTask):\n    default_config = {"k": 1}\n',
            encoding="utf-8",
        )
    write_json(native / "SharedTask.json", {"k": 2})

    # 受限插件按文件名 stem 匹配 -> 「插件配置」且受限但原生存在可编辑/部署
    restricted_dir = runtime / "ok_import" / "secret_plug"
    restricted_dir.mkdir(parents=True)
    secret_manifest = restricted_dir / "manifest.json"
    write_json(secret_manifest, {"script_name": "Secret"})
    write_json(native / "SecretPlugTask.json", {"x": 1})

    # 仅存在于面板目录的残留文件 -> 「未归类配置」且标记 unavailable（不可编辑/部署）
    write_json(quick / "OrphanQuick.json", {"old": True})

    real_open = Path.open

    def deny_secret(path, *args, **kwargs):
        if path == secret_manifest:
            raise PermissionError("denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", deny_secret)
    catalog = discover_plugin_configs(
        runtime_root=runtime, native_config_dir=native, existing_quick_dir=quick
    )
    by_name = {item["filename"]: item for item in get_all_config_info(catalog)}
    deployable = {name.casefold() for name in catalog.deployable_filenames()}
    editable = {name.casefold() for name in catalog.editable_filenames()}

    assert by_name["SharedTask.json"]["group"] == PLUGIN_CONFIG_GROUP
    assert by_name["SharedTask.json"]["source"]["status"] == "conflict"
    assert not by_name["SharedTask.json"]["editable"]
    assert "sharedtask.json" not in editable
    assert "sharedtask.json" not in deployable

    assert by_name["SecretPlugTask.json"]["group"] == PLUGIN_CONFIG_GROUP
    assert by_name["SecretPlugTask.json"]["source"]["status"] == "restricted"
    assert by_name["SecretPlugTask.json"]["editable"]
    assert "secretplugtask.json" in editable
    assert "secretplugtask.json" in deployable

    assert by_name["OrphanQuick.json"]["group"] == UNCLASSIFIED_CONFIG_GROUP
    assert by_name["OrphanQuick.json"]["source"]["kind"] == "unclassified"
    assert "orphanquick.json" not in deployable

    # 扫描完整时，仅存在于面板目录的残留文件标记为 unavailable 且不可编辑/部署
    monkeypatch.undo()
    write_json(
        secret_manifest,
        {"script_name": "Secret", "tasks": []},
    )
    clean_catalog = discover_plugin_configs(
        runtime_root=runtime, native_config_dir=native, existing_quick_dir=quick
    )
    clean_by_name = {
        item["filename"]: item for item in get_all_config_info(clean_catalog)
    }
    assert clean_by_name["OrphanQuick.json"]["group"] == UNCLASSIFIED_CONFIG_GROUP
    assert clean_by_name["OrphanQuick.json"]["source"]["status"] == "unavailable"
    assert not clean_by_name["OrphanQuick.json"]["editable"]
    assert "orphanquick.json" not in {
        name.casefold() for name in clean_catalog.editable_filenames()
    }
    assert "orphanquick.json" not in {
        name.casefold() for name in clean_catalog.deployable_filenames()
    }
