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
    catalog = discover_plugin_configs(runtime_root=runtime, native_config_dir=native)
    entry = catalog.get_entry("SampleTask.json")
    assert entry is not None and entry.editable
    assert entry.to_source_dict()["metadataSource"] == "ast"

    file = next(
        item
        for item in get_all_config_info(catalog)
        if item["filename"] == entry.filename
    )
    assert file["group"] == "插件配置"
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
