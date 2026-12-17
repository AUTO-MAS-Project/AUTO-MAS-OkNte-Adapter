#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2024-2025 DLmaster361
#   Copyright © 2025 MoeSnowyFox
#   Copyright © 2025-2026 AUTO-MAS Team
#   This file is part of AUTO-MAS.
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#   Contact: DLmaster_361@163.com
"""OK-NTE 覆写常规配置目录、字段枚举与文件保存业务。"""

import calendar
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from auto_mas_core.host.core import Config
from auto_mas_core.host.utils import get_logger

from .config import OkNteConfig as RuntimeOkNteConfig
from .config_schema import (
    CONFIG_DISPLAY_NAMES,
    CONFIG_GROUPS,
    DAILY_ROUTINE_CONFIGS_FILE,
    DAILY_ROUTINE_TASK_FILE,
    DEFAULT_CONFIG_DATA,
    TASK_INDEX_MAP,
    UNCLASSIFIED_CONFIG_GROUP,
    _normalize_daily_routine_items,
    _translate,
    build_fields_for_config,
    get_all_config_info,
    load_oknte_option_labels,
    merge_oknte_config_data,
    read_oknte_json_object,
    write_oknte_config_data,
)
from .config_sync import (
    ConfigSyncResult,
    UnsafeConfigPathError,
    safe_config_file_path,
)
from .plugin_configs import (
    PluginConfigCatalog,
    PluginFieldMeta,
    build_plugin_fields,
    discover_plugin_configs,
)
from .tools.backup_archive import ensure_quick_config_dir_with_sync
from .tools.runtime import runtime_dir

logger = get_logger("托管管理 API")


class PartialConfigSaveError(RuntimeError):
    """批量保存中途失败时携带已落盘文件名，供面板精确刷新受影响配置。"""

    def __init__(self, message: str, updated_files: list[str]) -> None:
        super().__init__(message)
        self.updated_files = list(updated_files)


def resolve_root_layout(root_path: Path) -> dict[str, str]:
    """区分独立本体与启动器安装布局，返回规范化后的根目录与派生脚本路径。"""
    resolved = root_path.expanduser().resolve()
    if not resolved.is_dir():
        raise ValueError(f"目录不存在: {resolved}")

    runtime = runtime_dir(resolved)
    launcher_exe = resolved / "ok-nte.exe"
    runtime_exe = runtime / "ok-nte.exe"
    if launcher_exe.is_file():
        script_path = launcher_exe
    elif runtime_exe.is_file():
        script_path = runtime_exe
    else:
        raise ValueError("所选目录中未找到 ok-nte.exe，请选择 OK-NTE 安装根目录")

    config_path = runtime / "configs"
    log_path = runtime / "logs" / "ok-script.log"
    return {
        "rootPath": str(resolved),
        "scriptPath": str(script_path),
        "configPath": str(config_path),
        "logPath": str(log_path),
        "configPathMode": "Folder",
    }


_BUILTIN_EDITABLE_KEYS = {
    name.casefold() for names in CONFIG_GROUPS.values() for name in names
}


def _oknte_script_config(script_id: str) -> tuple[uuid.UUID, RuntimeOkNteConfig]:
    script_uid = uuid.UUID(script_id)
    script_config = Config.ScriptConfig[script_uid]
    if not isinstance(script_config, RuntimeOkNteConfig):
        raise ValueError("托管配置类型错误, 不是 OK-NTE 类型")
    return script_uid, script_config


def preview_task_argument(script_id: str, task_index: int) -> str:
    """Resolve the same task argument used when dispatching the account."""
    from .tools.arguments import task_argument

    _, script_config = _oknte_script_config(script_id)
    root_path = script_config.Info.RootPath
    if root_path is None:
        raise ValueError("请设置 OK-NTE 脚本路径")
    return task_argument(root_path, task_index)


def _oknte_mas_config_context(
    script_id: str, user_id: str
) -> tuple[RuntimeOkNteConfig, Path, PluginConfigCatalog, ConfigSyncResult]:
    script_uid, script_config = _oknte_script_config(script_id)
    user_uid = uuid.UUID(user_id)
    if user_uid not in script_config.UserData:
        raise ValueError("OK-NTE 账号不存在，请刷新后重试")
    if script_config.is_locked:
        raise ValueError("OK-NTE 正在运行，请结束任务后编辑")
    mas_config_dir, catalog, sync_result = ensure_quick_config_dir_with_sync(
        str(script_uid), str(user_uid), script_config
    )
    for warning in catalog.warnings:
        logger.warning(f"OK-NTE 插件发现提示: {warning}")
    return script_config, mas_config_dir, catalog, sync_result


def _oknte_mas_config_dir(script_id: str, user_id: str) -> Path:
    _, mas_config_dir, _, _ = _oknte_mas_config_context(script_id, user_id)
    return mas_config_dir


def _oknte_config_file_path(config_dir: Path, filename: str) -> Path:
    try:
        return safe_config_file_path(config_dir, filename)
    except UnsafeConfigPathError as exc:
        raise ValueError(f"配置文件路径非法或不受信任: {exc}") from exc


def _resolve_actual_filename(config_dir: Path, filename: str) -> str:
    """按 Windows 大小写不敏感语义查找目录中已有文件名，不存在则返回原名。"""
    if config_dir.is_dir():
        target_key = filename.casefold()
        try:
            for entry in config_dir.iterdir():
                if entry.name.casefold() == target_key:
                    return entry.name
        except OSError:
            pass
    return filename


def _has_internal_keys(obj: Any) -> bool:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(key, str) and key.startswith("_"):
                return True
            if _has_internal_keys(value):
                return True
    elif isinstance(obj, list):
        return any(_has_internal_keys(item) for item in obj)
    return False


def _has_hidden_meta(meta: PluginFieldMeta | None) -> bool:
    if meta is None:
        return False
    if meta.hidden:
        return True
    return any(_has_hidden_meta(child) for child in meta.children.values())


def _sanitize_list_patch(
    patch_list: list[Any],
    existing_list: Any,
) -> list[Any]:
    """保护列表中对象元素内的 `_` 内部键：拒绝修改/伪造内部键，并按 (id, 出现次序) 或索引保留原内部键。"""
    existing_items = existing_list if isinstance(existing_list, list) else []
    existing_buckets_by_id: dict[str, list[dict[str, Any]]] = {}
    for item in existing_items:
        if isinstance(item, dict):
            item_id = item.get("id")
            if isinstance(item_id, str) and item_id:
                existing_buckets_by_id.setdefault(item_id, []).append(item)
    consumed_by_id: dict[str, int] = {}

    sanitized: list[Any] = []
    for idx, item in enumerate(patch_list):
        existing_match: Any = None
        if isinstance(item, dict):
            item_id = item.get("id")
            if isinstance(item_id, str) and item_id in existing_buckets_by_id:
                bucket = existing_buckets_by_id[item_id]
                occ = consumed_by_id.get(item_id, 0)
                if occ < len(bucket):
                    existing_match = bucket[occ]
                    consumed_by_id[item_id] = occ + 1
            elif idx < len(existing_items) and isinstance(existing_items[idx], dict):
                existing_match = existing_items[idx]
            cleaned = _sanitize_dict_patch(item, existing_match, hidden_meta={})
            if isinstance(existing_match, dict):
                for key, val in existing_match.items():
                    if isinstance(key, str) and key.startswith("_"):
                        cleaned[key] = deepcopy(val)
            sanitized.append(cleaned)
        elif isinstance(item, list):
            if (
                idx < len(existing_items)
                and isinstance(existing_items[idx], dict)
                and _has_internal_keys(existing_items[idx])
            ):
                raise ValueError("列表项包含受保护的内部状态，不能替换为数组")
            existing_match = (
                existing_items[idx]
                if idx < len(existing_items) and isinstance(existing_items[idx], list)
                else []
            )
            sanitized.append(_sanitize_list_patch(item, existing_match))
        else:
            if (
                idx < len(existing_items)
                and isinstance(existing_items[idx], dict)
                and _has_internal_keys(existing_items[idx])
            ):
                raise ValueError("列表项包含受保护的内部状态，不能被标量覆盖")
            sanitized.append(deepcopy(item))
    return sanitized


def _sanitize_dict_patch(
    patch: dict[str, Any],
    existing: Any,
    *,
    hidden_meta: dict[str, PluginFieldMeta],
) -> dict[str, Any]:
    """剥离 `_` 内部键与插件声明的 hidden 字段，防止覆盖含内部键或隐藏子字段的子对象。"""
    existing_dict = existing if isinstance(existing, dict) else {}
    cleaned: dict[str, Any] = {}
    for key, value in patch.items():
        if not isinstance(key, str) or key.startswith("_"):
            continue
        meta = hidden_meta.get(key)
        if meta is not None and meta.hidden:
            continue
        existing_val = existing_dict.get(key)
        protected_object = (
            isinstance(existing_val, dict) and _has_internal_keys(existing_val)
        ) or _has_hidden_meta(meta)
        if isinstance(value, dict):
            child_meta = meta.children if meta is not None else {}
            cleaned[key] = _sanitize_dict_patch(
                value, existing_val, hidden_meta=child_meta
            )
        elif isinstance(value, list):
            if protected_object:
                raise ValueError(
                    f"字段 {key} 包含受保护的内部状态或隐藏子项，不能被替换为列表"
                )
            cleaned[key] = _sanitize_list_patch(value, existing_val)
        else:
            if protected_object:
                raise ValueError(
                    f"字段 {key} 包含受保护的内部状态或隐藏子项，不能被标量覆盖"
                )
            cleaned[key] = deepcopy(value)
    return cleaned


def list_configs_with_warnings(
    script_id: str, user_id: str
) -> tuple[list[dict[str, Any]], dict[str, str], Path, list[str]]:
    """从同一次扫描和同步返回面板配置及发现告警。"""
    script_config, mas_config_dir, catalog, sync_result = _oknte_mas_config_context(
        script_id, user_id
    )

    root_path = script_config.Info.RootPath
    option_labels = load_oknte_option_labels(root_path) if root_path else {}

    configs_info = get_all_config_info(catalog)
    if script_config.Script.ConfigPathMode == "File":
        config_path = script_config.Script.ConfigPath
        if config_path is None:
            raise ValueError("ConfigPath未配置，请检查路径设置")
        filename = config_path.name
        target_key = filename.casefold()
        matched = [
            info for info in configs_info if info["filename"].casefold() == target_key
        ]
        if matched:
            configs_info = matched
        else:
            entry = catalog.get_entry(filename)
            if entry is not None:
                configs_info = [
                    {
                        "filename": entry.filename,
                        "displayName": entry.translated_display_name(option_labels),
                        "group": entry.group,
                        "taskIndex": None,
                        "fieldCount": max(
                            len(entry.fields), len(entry.default_config), 1
                        ),
                        "editable": entry.editable,
                        "source": entry.to_source_dict(),
                    }
                ]
            else:
                builtin_group = catalog.builtin_group_of(filename)
                if builtin_group is not None:
                    display_name = next(
                        (
                            label
                            for registered, label in CONFIG_DISPLAY_NAMES.items()
                            if registered.casefold() == target_key
                        ),
                        _translate(filename.removesuffix(".json"), option_labels),
                    )
                    task_index = next(
                        (
                            index
                            for registered, index in TASK_INDEX_MAP.items()
                            if registered.casefold() == target_key
                        ),
                        None,
                    )
                    configs_info = [
                        {
                            "filename": filename,
                            "displayName": display_name,
                            "group": builtin_group,
                            "taskIndex": task_index,
                            "fieldCount": 1,
                            "editable": True,
                            "source": {
                                "kind": "builtin",
                                "pluginId": None,
                                "pluginName": None,
                                "metadataSource": "json",
                                "status": "verified",
                                "warnings": [],
                            },
                        }
                    ]
                else:
                    configs_info = [
                        {
                            "filename": filename,
                            "displayName": _translate(
                                filename.removesuffix(".json"), option_labels
                            ),
                            "group": UNCLASSIFIED_CONFIG_GROUP,
                            "taskIndex": None,
                            "fieldCount": 1,
                            "editable": True,
                            "source": {
                                "kind": "unclassified",
                                "pluginId": None,
                                "pluginName": None,
                                "metadataSource": "json",
                                "status": "unverified",
                                "warnings": [],
                            },
                        }
                    ]

    corrupted_panel_keys = {name.casefold() for name in sync_result.corrupted_files}
    corrupted_native_keys = {
        name.casefold() for name in sync_result.corrupted_native_files
    }
    unsafe_keys = {name.casefold() for name in sync_result.unsafe_files}

    result = []
    for info in configs_info:
        filename = info["filename"]
        key = filename.casefold()
        actual_name = _resolve_actual_filename(mas_config_dir, filename)
        current_data: dict[str, Any] = {}
        parse_error = False
        editable = bool(info.get("editable", True))

        if key in unsafe_keys or key in corrupted_panel_keys:
            parse_error = True
            editable = False
        else:
            try:
                filepath = safe_config_file_path(mas_config_dir, actual_name)
                if filepath.exists():
                    current_data = read_oknte_json_object(filepath)
                elif key in corrupted_native_keys:
                    # 面板尚无独立有效文件且原生源文件已损坏，不得以默认值掩盖损坏态
                    parse_error = True
                    editable = False
            except Exception as exc:
                parse_error = True
                editable = False
                logger.warning(
                    f"OkNte 配置解析或校验失败: {mas_config_dir / actual_name}: {type(exc).__name__}: {exc}"
                )

        if parse_error:
            fields: list[dict[str, Any]] = []
            current_data = {}
        elif key in _BUILTIN_EDITABLE_KEYS:
            fields = build_fields_for_config(
                filename,
                current_data,
                option_labels,
                extra_routine_labels=catalog.routine_item_labels,
            )
        else:
            fields = build_plugin_fields(
                filename=filename,
                data=current_data,
                catalog=catalog,
                option_labels=option_labels,
            )

        display_name = info["displayName"]
        entry = catalog.get_entry(filename)
        if entry is not None and key not in _BUILTIN_EDITABLE_KEYS:
            display_name = entry.translated_display_name(option_labels)

        result.append(
            {
                **info,
                "displayName": display_name,
                "fields": fields,
                "currentData": current_data,
                "parseError": parse_error,
                "editable": editable,
            }
        )

    return result, option_labels, mas_config_dir, list(catalog.warnings)


def list_configs(
    script_id: str, user_id: str
) -> tuple[list[dict[str, Any]], dict[str, str], Path]:
    """保留旧 HTTP 和 MCP 接口的三个返回项。"""
    files, option_labels, mas_config_dir, _ = list_configs_with_warnings(
        script_id, user_id
    )
    return files, option_labels, mas_config_dir


def save_configs(script_id: str, user_id: str, *, configs: dict) -> list[str]:
    if not isinstance(configs, dict):
        raise ValueError("配置更新载荷必须是对象")

    script_config, mas_config_dir, catalog, sync_result = _oknte_mas_config_context(
        script_id, user_id
    )
    mas_config_dir.mkdir(parents=True, exist_ok=True)
    corrupted_panel_keys = {name.casefold() for name in sync_result.corrupted_files}
    corrupted_native_keys = {
        name.casefold() for name in sync_result.corrupted_native_files
    }
    unsafe_keys = {name.casefold() for name in sync_result.unsafe_files}

    file_mode = script_config.Script.ConfigPathMode == "File"
    allowed_file_key: str | None = None
    if file_mode:
        config_path = script_config.Script.ConfigPath
        if config_path is None:
            raise ValueError("ConfigPath未配置，请检查路径设置")
        allowed_file_key = config_path.name.casefold()
        for filename in configs:
            if not isinstance(filename, str) or filename.casefold() != allowed_file_key:
                raise ValueError("单文件模式只能编辑所选配置文件")

    editable_keys = {name.casefold(): name for name in catalog.editable_filenames()}

    # 阶段一：全量校验（文件名权限、符号链接安全、大小写重复目标、现有/原生文件可读性、内部键与隐藏字段保护）
    prepared_writes: list[tuple[str, Path, dict[str, Any]]] = []
    seen_targets: set[str] = set()
    for filename, patch in configs.items():
        if not isinstance(filename, str) or not filename:
            raise ValueError("配置文件名非法")
        if not isinstance(patch, dict):
            raise ValueError(f"配置文件 {filename} 的更新载荷必须是 JSON 对象")

        key = filename.casefold()
        entry = catalog.get_entry(filename)
        if not file_mode:
            if key not in editable_keys:
                raise ValueError(f"配置文件 {filename} 当前不可编辑或未获授权")
            if entry is not None and not entry.editable:
                raise ValueError(
                    f"配置文件 {filename} 当前处于只读或冲突状态，禁止保存"
                )
        else:
            if entry is not None and (
                entry.status in {"conflict", "unavailable"} or not entry.editable
            ):
                raise ValueError(
                    f"配置文件 {filename} 当前处于冲突或只读状态，禁止保存"
                )

        if key in unsafe_keys or key in corrupted_panel_keys:
            raise ValueError(f"配置文件 {filename} 已损坏或路径不受信任，禁止保存")

        actual_name = _resolve_actual_filename(mas_config_dir, filename)
        filepath = _oknte_config_file_path(mas_config_dir, actual_name)
        target_key = actual_name.casefold()
        if target_key in seen_targets:
            raise ValueError(f"批量保存包含重复目标文件: {filename}")
        seen_targets.add(target_key)

        existing_data: dict[str, Any] = {}
        if filepath.exists():
            try:
                existing_data = read_oknte_json_object(filepath)
            except Exception as exc:
                raise ValueError(
                    f"配置文件 {actual_name} 已损坏，已暂停保存以防覆盖原数据: {exc}"
                ) from exc
        elif key in corrupted_native_keys:
            raise ValueError(
                f"原生配置文件 {filename} 已损坏，已暂停保存以防掩盖原数据"
            )

        hidden_meta = entry.fields if entry is not None else {}
        sanitized_patch = _sanitize_dict_patch(
            patch, existing_data, hidden_meta=hidden_meta
        )
        if not sanitized_patch and not filepath.exists():
            continue
        merged_data = merge_oknte_config_data(existing_data, sanitized_patch)
        if (
            key == DAILY_ROUTINE_TASK_FILE.casefold()
            and "Routine Items" in sanitized_patch
            and isinstance(merged_data.get("Routine Items"), list)
        ):
            merged_data["Routine Items"] = _normalize_daily_routine_items(
                merged_data["Routine Items"],
                extra_items=existing_data.get("Routine Items"),
            )
        prepared_writes.append((actual_name, filepath, merged_data))

    # 阶段二：依次原子写入（若中途失败，异常消息中附带已成功写入的文件名）
    updated_files: list[str] = []
    try:
        for actual_name, filepath, merged_data in prepared_writes:
            safe_config_file_path(mas_config_dir, actual_name)
            write_oknte_config_data(filepath, merged_data)
            updated_files.append(actual_name)
    except Exception as exc:
        if updated_files:
            raise PartialConfigSaveError(
                f"保存中断（已写入: {', '.join(updated_files)}）: {exc}",
                updated_files,
            ) from exc
        raise

    return updated_files


def _select_reference_script(plan_uid: uuid.UUID) -> RuntimeOkNteConfig | None:
    """多托管绑定同一计划表时按托管 UUID 升序稳定选取参考托管。"""
    candidates = [
        script
        for _, script in sorted(
            Config.ScriptConfig.items(), key=lambda pair: str(pair[0])
        )
        if isinstance(script, RuntimeOkNteConfig)
        and any(user.info.plan_mode == plan_uid for _, user in script.UserData.items())
    ]
    return candidates[0] if candidates else None


def plan_slot_detail(
    plan_id: str, day: str
) -> tuple[list[dict[str, Any]], dict[str, str], list[str], str | None]:
    """供面板计划页调用：返回含 baseData、overrides、currentData、optionLabels、warnings 与参考托管 ID。"""
    from .config import OkNtePlanConfig

    plan = Config.PlanConfig[uuid.UUID(plan_id)]
    if not isinstance(plan, OkNtePlanConfig):
        raise ValueError("不是 OkNte 计划表")
    group = (
        day
        if day == "ALL" or day in calendar.day_name
        else plan.day_group_of(day.removeprefix("Day"))
    )
    if group != day:
        raise ValueError("无效的计划日期")

    key = getattr(plan, group).Key
    reference = _select_reference_script(plan.uid)
    labels: dict[str, str] = {}
    routine_labels: dict[str, str] | None = None
    warnings: list[str] = []
    if reference is not None and reference.Info.RootPath:
        labels = load_oknte_option_labels(reference.Info.RootPath)
        ref_cfg_path = reference.Script.ConfigPath
        ref_native_dir = (
            ref_cfg_path.parent
            if ref_cfg_path is not None and reference.Script.ConfigPathMode == "File"
            else ref_cfg_path
        )
        ref_catalog = discover_plugin_configs(
            runtime_root=runtime_dir(reference.Info.RootPath),
            native_config_dir=ref_native_dir,
        )
        routine_labels = ref_catalog.routine_item_labels
        warnings = list(ref_catalog.warnings)

    files: list[dict[str, Any]] = []
    for info in get_all_config_info():
        name = info["filename"]
        if name not in (DAILY_ROUTINE_TASK_FILE, DAILY_ROUTINE_CONFIGS_FILE):
            continue
        source = deepcopy(DEFAULT_CONFIG_DATA.get(name, {}))
        if reference is not None:
            config_path = reference.Script.ConfigPath
            if config_path is None:
                raise ValueError("绑定托管未配置脚本配置路径")
            target = (
                config_path / name
                if reference.Script.ConfigPathMode == "Folder"
                else config_path
            )
            if target.name.casefold() == name.casefold() and target.is_file():
                source = read_oknte_json_object(target)
        overrides = deepcopy(key.Configs.get(name, {}))
        merged = merge_oknte_config_data(source, overrides)
        files.append(
            {
                **info,
                "fields": build_fields_for_config(
                    name, source, labels, extra_routine_labels=routine_labels
                ),
                "baseData": source,
                "currentData": merged,
                "parseError": False,
                "overrides": overrides,
            }
        )
    ref_id = str(reference.uid) if reference is not None else None
    return files, labels, warnings, ref_id


def plan_configs(
    plan_id: str,
    day: str,
    configs: dict | None = None,
    *,
    replace: bool = False,
):
    from .config import OkNtePlanConfig

    plan = Config.PlanConfig[uuid.UUID(plan_id)]
    if not isinstance(plan, OkNtePlanConfig):
        raise ValueError("不是 OkNte 计划表")
    group = (
        day
        if day == "ALL" or day in calendar.day_name
        else plan.day_group_of(day.removeprefix("Day"))
    )
    if group != day:
        raise ValueError("无效的计划日期")
    key = getattr(plan, group).Key
    if configs is not None:
        return group, {
            "Configs": configs
            if replace
            else merge_oknte_config_data(key.Configs, configs)
        }
    reference = next(
        (
            script
            for _, script in Config.ScriptConfig.items()
            if isinstance(script, RuntimeOkNteConfig)
            and any(
                user.info.plan_mode == plan.uid for _, user in script.UserData.items()
            )
        ),
        None,
    )
    labels = {}
    routine_labels: dict[str, str] | None = None
    if reference is not None:
        labels = (
            load_oknte_option_labels(reference.Info.RootPath)
            if reference.Info.RootPath
            else {}
        )
        if reference.Info.RootPath:
            ref_cfg_path = reference.Script.ConfigPath
            ref_native_dir = (
                ref_cfg_path.parent
                if ref_cfg_path is not None
                and reference.Script.ConfigPathMode == "File"
                else ref_cfg_path
            )
            ref_catalog = discover_plugin_configs(
                runtime_root=runtime_dir(reference.Info.RootPath),
                native_config_dir=ref_native_dir,
            )
            routine_labels = ref_catalog.routine_item_labels

    result = []
    for info in get_all_config_info():
        name = info["filename"]
        if name not in (DAILY_ROUTINE_TASK_FILE, DAILY_ROUTINE_CONFIGS_FILE):
            continue
        source = DEFAULT_CONFIG_DATA.get(name, {})
        if reference is not None:
            config_path = reference.Script.ConfigPath
            if config_path is None:
                raise ValueError("绑定托管未配置脚本配置路径")
            target = (
                config_path / name
                if reference.Script.ConfigPathMode == "Folder"
                else config_path
            )
            if target.name.casefold() == name.casefold() and target.is_file():
                source = read_oknte_json_object(target)
        result.append(
            {
                **info,
                "fields": build_fields_for_config(
                    name, source, labels, extra_routine_labels=routine_labels
                ),
                "currentData": merge_oknte_config_data(
                    source, key.Configs.get(name, {})
                ),
                "parseError": False,
                "overrides": key.Configs.get(info["filename"], {}),
            }
        )
    return result
