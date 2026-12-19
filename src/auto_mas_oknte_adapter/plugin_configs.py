#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#
#   This file is part of AUTO-MAS.
#
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

"""静态发现 OK-NTE 插件的配置文件与字段声明。"""

from __future__ import annotations

import ast
import json
import math
import os
import stat
from collections import ChainMap
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from itertools import islice
from pathlib import Path
from typing import Any, TypeAlias

from .config_schema import (
    CONFIG_DISPLAY_NAMES,
    CONFIG_GROUPS,
    DAILY_ROUTINE_ITEMS,
    PLUGIN_CONFIG_GROUP,
    SELECT_OPTIONS,
    UNCLASSIFIED_CONFIG_GROUP,
    _translate,
    merge_oknte_config_data,
)
from .config_sync import (
    UnsafeConfigPathError,
    _checked_descendant,
    _is_framework_filename,
    _path_info,
    _validate_path_component,
    safe_config_file_path,
)

JsonScalar: TypeAlias = bool | int | float | str | None

_MAX_FILE_BYTES = 512 * 1024
_MAX_AST_NODES = 25_000
_MAX_DEPTH = 64
_MAX_STATIC_WORK = 50_000
_MAX_PLUGIN_FILES = 64
_MAX_PLUGIN_DIR_ENTRIES = 1024
_MAX_ROOT_ENTRIES = 2048
_UNKNOWN = object()

_BUILTIN_NAMES = {
    "AnomalyPilgrimage.json",
    "DartTask.json",
    "DebugCharTask.json",
    "GoldenCrunchTask.json",
    "StoreTask.json",
    "VolleyballTask.json",
    "防止 NTE 移动鼠标.json",
    *CONFIG_DISPLAY_NAMES,
    *SELECT_OPTIONS,
    *(name for names in CONFIG_GROUPS.values() for name in names),
}
_BUILTIN_TRIGGER_NAMES = {
    "AutoCombatTask.json",
    "AutoLoginTask.json",
    "FastTravelTask.json",
    "HeistTask.json",
    "SkipDialogTask.json",
    "SoundTriggerTask.json",
}
_BUILTIN_GROUPS: dict[str, str] = {
    **{
        name.casefold(): (
            "触发配置" if name in _BUILTIN_TRIGGER_NAMES else "任务配置"
        )
        for name in _BUILTIN_NAMES
    },
    **{
        name.casefold(): group_name
        for group_name, names in CONFIG_GROUPS.items()
        for name in names
    },
}
_BUILTIN_EDITABLE = {
    name.casefold(): name for names in CONFIG_GROUPS.values() for name in names
}
_REGISTRY_KEYS = {
    "onetime_tasks",
    "trigger_tasks",
    "global_configs",
    "custom_tabs",
    "plugin_repositories",
}
_UNSUPPORTED_WIDGETS = {"button", "global", "callback", "unsupported_widget"}
_FIELD_TYPES = {
    "boolean": "bool",
    "bool": "bool",
    "integer": "int",
    "int": "int",
    "number": "float",
    "float": "float",
    "drop_down": "select",
    "dropdown": "select",
    "select": "select",
    "multi_selection": "list",
    "multi_select": "list",
    "list": "list",
    "text_edit": "multiline",
    "multiline": "multiline",
    "line_edit": "string",
    "text": "string",
    "string": "string",
    "file_selector": "file",
    "file": "file",
    "folder": "file",
    "object": "object",
    "null": "null",
}


@dataclass(slots=True)
class PluginFieldMeta:
    field_type: str | None = None
    label: str | None = None
    description: str = ""
    options: list[JsonScalar] | None = None
    sub_configs: list[dict[str, Any]] = field(default_factory=list)
    hidden: bool = False
    unsupported_widget: bool = False
    list_mode: str | None = None
    allow_duplication: bool | None = None
    file_selector: dict[str, Any] | None = None
    minimum: int | float | None = None
    maximum: int | float | None = None
    step: int | float | None = None
    children: dict[str, PluginFieldMeta] = field(default_factory=dict)


@dataclass(slots=True)
class PluginConfigEntry:
    filename: str
    display_name: str
    kind: str = "plugin"
    metadata_source: str = "ast"
    status: str = "verified"
    editable: bool = True
    plugin_id: str | None = None
    plugin_name: str | None = None
    plugin_version: str = ""
    default_config: dict[str, Any] = field(default_factory=dict)
    fields: dict[str, PluginFieldMeta] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    native_present: bool = False
    group: str = PLUGIN_CONFIG_GROUP

    def translated_display_name(self, option_labels: dict[str, str]) -> str:
        return _translate(self.display_name, option_labels)

    def to_source_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "pluginId": self.plugin_id,
            "pluginName": self.plugin_name,
            "metadataSource": self.metadata_source,
            "status": self.status,
            "warnings": list(self.warnings),
        }
        if self.plugin_version:
            payload["pluginVersion"] = self.plugin_version
        return payload


@dataclass(slots=True)
class PluginInfo:
    plugin_id: str
    display_name: str
    root: Path
    version: str = ""
    status: str = "verified"
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PluginConfigCatalog:
    entries: list[PluginConfigEntry] = field(default_factory=list)
    plugins: dict[str, PluginInfo] = field(default_factory=dict)
    routine_item_labels: dict[str, str] = field(
        default_factory=lambda: {
            item["id"]: item["label"] for item in DAILY_ROUTINE_ITEMS
        }
    )
    warnings: list[str] = field(default_factory=list)
    builtin_keys: set[str] = field(
        default_factory=lambda: {name.casefold() for name in _BUILTIN_NAMES}
    )
    builtin_groups: dict[str, str] = field(
        default_factory=lambda: dict(_BUILTIN_GROUPS)
    )
    entries_by_key: dict[str, PluginConfigEntry] = field(init=False)

    def __post_init__(self) -> None:
        self.entries_by_key = {
            entry.filename.casefold(): entry for entry in self.entries
        }

    def get_entry(self, filename: str) -> PluginConfigEntry | None:
        return self.entries_by_key.get(filename.casefold())

    def is_builtin_filename(self, filename: str) -> bool:
        return filename.casefold() in self.builtin_keys

    def builtin_group_of(self, filename: str) -> str | None:
        return self.builtin_groups.get(filename.casefold())

    def editable_filenames(self) -> set[str]:
        names = dict(_BUILTIN_EDITABLE)
        for entry in self.entries:
            key = entry.filename.casefold()
            if entry.editable:
                names[key] = entry.filename
            else:
                names.pop(key, None)
        return set(names.values())

    def deployable_filenames(self) -> set[str]:
        names = dict(_BUILTIN_EDITABLE)
        for entry in self.entries:
            key = entry.filename.casefold()
            if entry.status in {"unavailable", "conflict"}:
                names.pop(key, None)
            elif entry.status == "restricted":
                if entry.native_present and entry.editable:
                    names[key] = entry.filename
                else:
                    names.pop(key, None)
            elif entry.kind == "plugin" and (
                entry.status == "verified"
                or (entry.status == "unverified" and entry.native_present)
            ):
                names[key] = entry.filename
            elif entry.kind == "unclassified" and entry.native_present:
                names[key] = entry.filename
        return set(names.values())


class _StaticLimitError(ValueError):
    """静态声明超出解析预算。"""


@dataclass(slots=True)
class _ConfigCall:
    name: Any
    defaults: Any
    descriptions: Any
    types: Any


def _read_bounded(path: Path) -> bytes:
    with path.open("rb") as source:
        data = source.read(_MAX_FILE_BYTES + 1)
    if len(data) > _MAX_FILE_BYTES:
        raise _StaticLimitError(f"文件超过 {_MAX_FILE_BYTES} 字节")
    return data


def _read_ast(path: Path) -> ast.Module:
    tree = ast.parse(_read_bounded(path), filename=str(path))
    stack: list[tuple[ast.AST, int]] = [(tree, 1)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > _MAX_AST_NODES or depth > _MAX_DEPTH:
            raise _StaticLimitError("Python AST 节点数或嵌套深度超限")
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    return tree


def _is_scalar(value: Any) -> bool:
    return (
        value is None
        or type(value) in {str, bool, int}
        or (type(value) is float and math.isfinite(value))
    )


class _StaticReader:
    """读取少量显式声明语法，保留动态表达式的未知状态。"""

    def __init__(self) -> None:
        self.remaining = _MAX_STATIC_WORK

    def charge(self, units: int = 1) -> None:
        self.remaining -= units
        if self.remaining < 0:
            raise _StaticLimitError("静态声明展开预算超限")

    def json_value(self, value: Any, depth: int = 0) -> Any:
        self.charge()
        if depth > _MAX_DEPTH:
            raise _StaticLimitError("静态值嵌套深度超限")
        if _is_scalar(value):
            if isinstance(value, str):
                self.charge(len(value) // 16)
            return value
        if isinstance(value, (list, tuple)):
            values = [self.json_value(item, depth + 1) for item in value]
            return _UNKNOWN if any(item is _UNKNOWN for item in values) else values
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, item in value.items():
                if not isinstance(key, str):
                    return _UNKNOWN
                self.charge(1 + len(key) // 16)
                item = self.json_value(item, depth + 1)
                if item is _UNKNOWN:
                    return _UNKNOWN
                result[key] = item
            return result
        return _UNKNOWN

    def value(
        self,
        node: ast.AST | None,
        scope: Mapping[str, Any],
        *,
        instance_alias: str | None = None,
    ) -> Any:
        self.charge()
        if isinstance(node, ast.Constant):
            return node.value if _is_scalar(node.value) else _UNKNOWN
        key = _reference(node, instance_alias=instance_alias)
        if key is not None:
            return scope.get(key, _UNKNOWN)
        if isinstance(node, (ast.List, ast.Tuple)):
            return [
                self.value(item, scope, instance_alias=instance_alias)
                for item in node.elts
            ]
        if isinstance(node, ast.Dict):
            result: dict[Any, Any] = {}
            for key_node, value_node in zip(node.keys, node.values, strict=True):
                value = self.value(value_node, scope, instance_alias=instance_alias)
                if key_node is None:
                    if not isinstance(value, dict):
                        return _UNKNOWN
                    self.charge(len(value))
                    result.update(value)
                else:
                    key = self.value(key_node, scope, instance_alias=instance_alias)
                    if not _is_scalar(key):
                        return _UNKNOWN
                    result[key] = value
            return result
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = self.value(node.operand, scope, instance_alias=instance_alias)
            if type(value) in {int, float}:
                return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.Call):
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else None)
            )
            if name in {"Config", "ConfigOption"}:
                return self.config_call(
                    node, scope, name=name, instance_alias=instance_alias
                )
            if (
                name in {"tr", "_", "gettext"}
                and len(node.args) == 1
                and not node.keywords
            ):
                translated = self.value(
                    node.args[0], scope, instance_alias=instance_alias
                )
                return translated if isinstance(translated, str) else _UNKNOWN
        return _UNKNOWN

    def config_call(
        self,
        node: ast.Call,
        scope: Mapping[str, Any],
        *,
        name: str,
        instance_alias: str | None = None,
    ) -> _ConfigCall:
        args = [
            self.value(value, scope, instance_alias=instance_alias)
            for value in node.args
        ]
        kwargs = {
            argument.arg: self.value(
                argument.value, scope, instance_alias=instance_alias
            )
            for argument in node.keywords
            if argument.arg is not None
        }

        def argument(index: int, key: str, default: Any = _UNKNOWN) -> Any:
            if key in kwargs:
                return kwargs[key]
            return args[index] if index < len(args) else default

        defaults = argument(1, "default", kwargs.get("default_config", _UNKNOWN))
        return _ConfigCall(
            name=argument(0, "name"),
            defaults=defaults,
            descriptions=argument(3, "config_description")
            if name == "ConfigOption"
            else kwargs.get("config_description", _UNKNOWN),
            types=argument(4, "config_type")
            if name == "ConfigOption"
            else kwargs.get("config_type", _UNKNOWN),
        )

    def read_scope(
        self,
        statements: list[ast.stmt],
        scope: ChainMap[str, Any],
        *,
        instance_alias: str | None = None,
    ) -> list[_ConfigCall]:
        calls: list[_ConfigCall] = []
        for statement in statements:
            if isinstance(statement, ast.Assign):
                targets, expression = statement.targets, statement.value
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                targets, expression = [statement.target], statement.value
            elif isinstance(statement, ast.Expr):
                call = statement.value
                if not isinstance(call, ast.Call):
                    continue
                if (
                    isinstance(call.func, ast.Attribute)
                    and call.func.attr == "update"
                    and len(call.args) == 1
                    and not call.keywords
                ):
                    key = _reference(call.func.value, instance_alias=instance_alias)
                    if key is not None:
                        present = scope.get(key, _UNKNOWN)
                        patch = self.value(
                            call.args[0], scope, instance_alias=instance_alias
                        )
                        if isinstance(present, dict) and isinstance(patch, dict):
                            self.charge(len(present) + len(patch))
                            scope[key] = {**present, **patch}
                        elif isinstance(present, dict):
                            scope[key] = _UNKNOWN
                    continue
                value = self.value(call, scope, instance_alias=instance_alias)
                if isinstance(value, _ConfigCall):
                    calls.append(value)
                continue
            else:
                continue

            value = self.value(expression, scope, instance_alias=instance_alias)
            if isinstance(value, _ConfigCall):
                calls.append(value)
            for target in targets:
                if isinstance(target, ast.Subscript):
                    container_key = _reference(
                        target.value, instance_alias=instance_alias
                    )
                    if container_key is not None:
                        index_key = self.value(
                            target.slice, scope, instance_alias=instance_alias
                        )
                        present = scope.get(container_key, _UNKNOWN)
                        if isinstance(present, dict) and _is_scalar(index_key):
                            self.charge(len(present) + 1)
                            scope[container_key] = {**present, index_key: value}
                    continue
                key = _reference(target, instance_alias=instance_alias)
                if key is not None:
                    scope[key] = value
        return calls


def _reference(
    node: ast.AST | None, *, instance_alias: str | None = None
) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        owner = node.value.id
        if instance_alias is not None and owner == instance_alias:
            return f"self.{node.attr}"
        if owner in {"self", "cls"}:
            return f"{owner}.{node.attr}"
    return None


def _filename(name: Any) -> str | None:
    if not isinstance(name, str) or not name:
        return None
    name = name if name.casefold().endswith(".json") else f"{name}.json"
    try:
        _validate_path_component(name)
    except UnsafeConfigPathError:
        return None
    return name


def _nonempty_string(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _sub_configs(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        rules = raw.items()
    elif isinstance(raw, list):
        rules = (
            (item["value"], item.get("fields"))
            for item in raw
            if isinstance(item, dict) and "value" in item
        )
    else:
        return []
    result: list[dict[str, Any]] = []
    for value, fields in rules:
        if not _is_scalar(value):
            continue
        if isinstance(fields, str):
            fields = [fields]
        if isinstance(fields, (list, tuple)):
            keys = [key for key in fields if isinstance(key, str) and key]
            if keys:
                result.append({"value": value, "fields": keys})
    return result


def _number(value: Any) -> int | float | None:
    return value if type(value) in {int, float} and _is_scalar(value) else None


def _read_field_metadata(
    reader: _StaticReader,
    *,
    types: Any,
    descriptions: Any,
    defaults: Any,
    depth: int = 0,
) -> dict[str, PluginFieldMeta]:
    if depth > _MAX_DEPTH:
        raise _StaticLimitError("字段元数据嵌套深度超限")
    types = types if isinstance(types, dict) else {}
    descriptions = descriptions if isinstance(descriptions, dict) else {}
    defaults = defaults if isinstance(defaults, dict) else {}
    reader.charge(len(types) + len(descriptions) + len(defaults))
    fields: dict[str, PluginFieldMeta] = {}
    for name in dict.fromkeys((*types, *descriptions)):
        if not isinstance(name, str):
            continue
        reader.charge(1 + len(name) // 16)
        raw = types.get(name)
        spec = raw if isinstance(raw, dict) else {}
        widget = spec.get("type", spec.get("widget", raw))
        widget = widget.casefold() if isinstance(widget, str) else None

        options = spec.get("options")
        available = spec.get("options_available", spec.get("optionsAvailable"))
        if not isinstance(options, (list, tuple)):
            options = available
        if isinstance(options, (list, tuple)):
            reader.charge(len(options))
            options = [reader.json_value(item) for item in options if _is_scalar(item)]
        else:
            options = None

        field_type = _FIELD_TYPES.get(widget) if widget is not None else None
        default_is_list = isinstance(defaults.get(name), (list, tuple))
        if (
            field_type == "select"
            and default_is_list
            and isinstance(available, (list, tuple))
        ):
            field_type = "list"
        if field_type is None and options is not None:
            field_type = "list" if default_is_list else "select"

        list_mode = spec.get("listMode", spec.get("list_mode"))
        if list_mode not in ("multiple", "ordered"):
            list_mode = (
                "multiple"
                if widget in {"multi_selection", "multi_select"}
                else "ordered"
            )

        raw_allow_dup = spec.get("allow_duplication", spec.get("allowDuplication"))
        if isinstance(raw_allow_dup, bool):
            allow_duplication: bool | None = raw_allow_dup
        elif list_mode == "multiple":
            allow_duplication = False
        else:
            allow_duplication = None

        selector = None
        if field_type == "file":
            selector_type = spec.get(
                "selectorType",
                spec.get("selector_type", "folder" if widget == "folder" else "file"),
            )
            file_filter = spec.get("filter", spec.get("file_filter"))
            selector = {
                "selectorType": "folder" if selector_type == "folder" else "file",
                "filter": reader.json_value(file_filter)
                if isinstance(file_filter, str)
                else None,
            }

        rules = _sub_configs(spec.get("sub_configs", spec.get("subConfigs")))
        rules = reader.json_value(rules)
        description = (
            _nonempty_string(descriptions.get(name))
            or _nonempty_string(spec.get("description"))
            or ""
        )
        label = _nonempty_string(spec.get("label"))
        fields[name] = PluginFieldMeta(
            field_type=field_type,
            label=reader.json_value(label),
            description=reader.json_value(description),
            options=options,
            sub_configs=rules,
            hidden=spec.get("hidden") is True,
            unsupported_widget=(
                widget in _UNSUPPORTED_WIDGETS
                or spec.get("unsupported_widget") is True
                or (widget is None and ("buttons" in spec or "callback" in spec))
            ),
            list_mode=list_mode,
            allow_duplication=allow_duplication,
            file_selector=selector,
            minimum=_number(spec.get("min", spec.get("minimum"))),
            maximum=_number(spec.get("max", spec.get("maximum"))),
            step=_number(spec.get("step")),
            children=_read_field_metadata(
                reader,
                types=spec.get("children", spec.get("properties")),
                descriptions=None,
                defaults=defaults.get(name),
                depth=depth + 1,
            )
            if "children" in spec or "properties" in spec
            else {},
        )
    return fields


def _call_entry(
    reader: _StaticReader, call: _ConfigCall, *, plugin: PluginInfo
) -> PluginConfigEntry | None:
    filename = _filename(call.name)
    if filename is None:
        return None
    defaults = reader.json_value(call.defaults)
    return PluginConfigEntry(
        filename=filename,
        display_name=filename[:-5],
        plugin_id=plugin.plugin_id,
        plugin_name=plugin.display_name,
        plugin_version=plugin.version,
        default_config=defaults if isinstance(defaults, dict) else {},
        fields=_read_field_metadata(
            reader, types=call.types, descriptions=call.descriptions, defaults=defaults
        ),
    )


def _task_reference(raw: Any) -> tuple[str, str] | None:
    if isinstance(raw, (tuple, list)) and len(raw) == 2:
        module, class_name = raw
    elif isinstance(raw, dict):
        module = raw.get("module", raw.get("path"))
        class_name = raw.get("class_name", raw.get("class"))
    elif isinstance(raw, str):
        module, separator, class_name = raw.partition(":")
        if not separator:
            class_name = module.replace("\\", "/").rsplit("/", 1)[-1]
            class_name = class_name.removesuffix(".py").rsplit(".", 1)[-1]
    else:
        return None
    if not isinstance(module, str) or not module or not isinstance(class_name, str):
        return None
    return (module, class_name) if class_name.isidentifier() else None


def _entry_sequence(raw: Any) -> list[Any]:
    return raw if isinstance(raw, list) else []


def _module_parts(module: str, *, plugin_folder: Path) -> tuple[str, ...]:
    if "\\" in module or module.startswith("/") or ":" in module:
        raise UnsafeConfigPathError(f"不安全的插件模块路径：{module}")
    if module.endswith(".py") or "/" in module:
        parts = tuple(module.split("/"))
        if not parts[-1].endswith(".py"):
            raise UnsafeConfigPathError(f"插件任务入口必须是 Python 文件：{module}")
        for part in parts:
            _validate_path_component(part)
        return parts

    parts = tuple(module.split("."))
    if not all(part.isidentifier() for part in parts):
        raise UnsafeConfigPathError(f"无效的插件模块名：{module}")
    if (
        len(parts) >= 3
        and parts[0].casefold() == plugin_folder.parent.name.casefold()
        and parts[1].casefold() == plugin_folder.name.casefold()
    ):
        parts = parts[2:]
    return (*parts[:-1], f"{parts[-1]}.py")


def _scan_paths(path: Path, *, limit: int) -> list[Path]:
    with os.scandir(path) as entries:
        paths = [Path(entry.path) for entry in islice(entries, limit + 1)]
    if len(paths) > limit:
        raise _StaticLimitError(f"目录条目超过 {limit} 个")
    return sorted(paths, key=lambda item: (item.name.casefold(), item.name))


def _registry(
    runtime_root: Path, warnings: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    builtin_groups: dict[str, str] = {}
    known_plugins: dict[str, str] = {}
    try:
        path = _checked_descendant(runtime_root, ("src", "config.py"), file=True)
        tree = _read_ast(path)
        reader = _StaticReader()
        scope: ChainMap[str, Any] = ChainMap()
        reader.read_scope(tree.body, scope)
        values: dict[str, Any] = {}
        config = scope.get("config")
        if isinstance(config, dict):
            values.update({key: config[key] for key in _REGISTRY_KEYS if key in config})
        values.update({key: scope[key] for key in _REGISTRY_KEYS if key in scope})

        for key, group_name in (
            ("onetime_tasks", "任务配置"),
            ("trigger_tasks", "触发配置"),
            ("custom_tabs", "常规"),
        ):
            for raw in _entry_sequence(values.get(key)):
                reference = _task_reference(raw)
                filename = _filename(reference[1]) if reference is not None else None
                if filename is not None:
                    builtin_groups[filename.casefold()] = group_name

        for raw in _entry_sequence(values.get("global_configs")):
            filename = _filename(raw.name if isinstance(raw, _ConfigCall) else raw)
            if filename is not None:
                builtin_groups[filename.casefold()] = "全局配置"

        for raw in _entry_sequence(values.get("plugin_repositories")):
            if isinstance(raw, dict):
                url = _nonempty_string(raw.get("url"))
                plugin_id = _nonempty_string(raw.get("file_name"))
                name = _nonempty_string(raw.get("name")) or _nonempty_string(
                    raw.get("script_name")
                )
            elif isinstance(raw, str):
                url, plugin_id, name = raw, None, None
            else:
                continue
            repo_name = (
                url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git") if url else ""
            )
            key = plugin_id or repo_name
            if key:
                known_plugins[key.casefold()] = name or key
    except FileNotFoundError:
        return builtin_groups, known_plugins
    except (OSError, ValueError, SyntaxError, RecursionError, LookupError) as error:
        warnings.append(
            f"无法静态读取 OK-NTE 内置配置声明 {runtime_root / 'src' / 'config.py'}：{error}"
        )
    return builtin_groups, known_plugins


_MAX_BASE_FILES = 8
_MAX_BASE_DEPTH = 4


def _imported_symbols(tree: ast.Module) -> dict[str, tuple[str, str]]:
    """收集顶层 `from module import Symbol [as Alias]` 映射，仅用于受限基类常量解析。"""
    imports: dict[str, tuple[str, str]] = {}
    for statement in tree.body:
        if (
            isinstance(statement, ast.ImportFrom)
            and statement.level == 0
            and statement.module
        ):
            for alias in statement.names:
                if alias.name == "*":
                    continue
                local_name = alias.asname or alias.name
                imports[local_name] = (statement.module, alias.name)
    return imports


def _resolve_static_module_file(
    module: str, *, plugin_root: Path, runtime_root: Path | None
) -> Path | None:
    parts = tuple(module.split("."))
    if not parts or not all(part.isidentifier() for part in parts):
        return None
    candidates: list[tuple[Path, tuple[str, ...]]] = []
    if parts[0] == "src" and runtime_root is not None:
        candidates.append((runtime_root, (*parts[:-1], f"{parts[-1]}.py")))
        candidates.append((runtime_root, (*parts, "__init__.py")))
    else:
        candidates.append((plugin_root, (*parts[:-1], f"{parts[-1]}.py")))
        candidates.append((plugin_root, (*parts, "__init__.py")))
    for root, rel_parts in candidates:
        try:
            return _checked_descendant(root, rel_parts, file=True)
        except (OSError, ValueError):
            continue
    return None


def _collect_base_class_constants(
    tree: ast.Module,
    class_node: ast.ClassDef,
    *,
    plugin_root: Path,
    runtime_root: Path | None,
    reader: _StaticReader,
    visited: set[tuple[Path, str]],
    depth: int = 0,
) -> dict[str, Any]:
    """在安全预算内静态读取直接/间接基类的纯字面量类常量（绝不执行任何代码）。"""
    if depth >= _MAX_BASE_DEPTH or len(visited) >= _MAX_BASE_FILES:
        return {}
    imports = _imported_symbols(tree)
    local_classes = {
        stmt.name: stmt for stmt in tree.body if isinstance(stmt, ast.ClassDef)
    }
    constants: dict[str, Any] = {}

    for base_expr in reversed(class_node.bases):
        if not isinstance(base_expr, ast.Name):
            continue
        base_name = base_expr.id
        if base_name in local_classes:
            base_tree = tree
            target_class = local_classes[base_name]
            base_path = plugin_root / "__local__"
        elif base_name in imports:
            mod_name, orig_name = imports[base_name]
            base_path = _resolve_static_module_file(
                mod_name, plugin_root=plugin_root, runtime_root=runtime_root
            )
            if base_path is None:
                continue
            visit_key = (base_path, orig_name)
            if visit_key in visited or len(visited) >= _MAX_BASE_FILES:
                continue
            visited.add(visit_key)
            try:
                base_tree = _read_ast(base_path)
            except (OSError, ValueError, SyntaxError, RecursionError):
                continue
            target_class = next(
                (
                    stmt
                    for stmt in base_tree.body
                    if isinstance(stmt, ast.ClassDef) and stmt.name == orig_name
                ),
                None,
            )
            if target_class is None:
                continue
        else:
            continue

        # 先递归采集更上层基类常量，再让当前基类覆盖
        inherited = _collect_base_class_constants(
            base_tree,
            target_class,
            plugin_root=plugin_root,
            runtime_root=runtime_root,
            reader=reader,
            visited=visited,
            depth=depth + 1,
        )
        constants.update(inherited)

        base_module_scope: ChainMap[str, Any] = ChainMap()
        try:
            reader.read_scope(base_tree.body, base_module_scope)
            base_scope = base_module_scope.new_child()
            for key, val in inherited.items():
                base_scope[f"cls.{key}"] = val
                base_scope[f"self.{key}"] = val
            reader.read_scope(target_class.body, base_scope)
        except _StaticLimitError:
            break
        for key, val in base_scope.maps[0].items():
            if "." in key or val is _UNKNOWN or isinstance(val, _ConfigCall):
                continue
            constants[key] = val

    return constants


def _source_entries(
    source: Path,
    *,
    class_names: set[str] | None,
    plugin: PluginInfo,
    runtime_root: Path | None = None,
    single_task_plugin: bool = False,
) -> tuple[list[PluginConfigEntry], set[str]]:
    tree = _read_ast(source)
    reader = _StaticReader()
    module_scope: ChainMap[str, Any] = ChainMap()
    calls = reader.read_scope(tree.body, module_scope)
    entries: list[PluginConfigEntry] = []
    found: set[str] = set()

    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        if class_names is not None and node.name not in class_names:
            continue
        inherited_constants = _collect_base_class_constants(
            tree,
            node,
            plugin_root=plugin.root,
            runtime_root=runtime_root,
            reader=reader,
            visited=set(),
        )
        scope = module_scope.new_child()
        for key, val in inherited_constants.items():
            scope[f"self.{key}"] = val
            scope[f"cls.{key}"] = val

        class_calls = reader.read_scope(node.body, scope)
        seeded_keys = ("default_config", "config_type", "config_description")
        # 同步类体自定义静态常量（如 TASK_NAME、CONF_*）到 self.* / cls.*
        for key, val in list(scope.maps[0].items()):
            if "." in key or val is _UNKNOWN or isinstance(val, _ConfigCall):
                continue
            scope[f"self.{key}"] = val
            scope[f"cls.{key}"] = val

        had_class_decl = any(f"self.{k}" in scope.maps[0] for k in seeded_keys)
        for key in seeded_keys:
            scope.maps[0].setdefault(f"self.{key}", {})

        for statement in node.body:
            if not isinstance(statement, ast.FunctionDef):
                continue
            if statement.name == "__init__":
                class_calls.extend(reader.read_scope(statement.body, scope))
            elif statement.name == "setup_config":
                # 兼容 @classmethod def setup_config(cls, instance, daily=False) 与实例方法
                arg_names = [arg.arg for arg in statement.args.args]
                instance_alias = (
                    arg_names[1]
                    if len(arg_names) >= 2 and arg_names[0] == "cls"
                    else (arg_names[0] if arg_names else None)
                )
                class_calls.extend(
                    reader.read_scope(
                        statement.body, scope, instance_alias=instance_alias
                    )
                )

        has_nonempty_decl = had_class_decl or any(
            isinstance(scope.maps[0].get(f"self.{k}"), dict)
            and bool(scope.maps[0].get(f"self.{k}"))
            for k in seeded_keys
        )
        if class_names is None and not has_nonempty_decl:
            calls.extend(class_calls)
            continue
        if class_names is None and (node.name.startswith("_") or not node.bases):
            continue

        found.add(node.name)
        calls.extend(class_calls)
        entry = _call_entry(
            reader,
            _ConfigCall(
                name=node.name,
                defaults=scope.get("self.default_config", _UNKNOWN),
                descriptions=scope.get("self.config_description", _UNKNOWN),
                types=scope.get("self.config_type", _UNKNOWN),
            ),
            plugin=plugin,
        )
        if entry is not None:
            resolved_name = (
                _nonempty_string(scope.get("self.name"))
                or _nonempty_string(scope.get("self.TASK_NAME"))
                or _nonempty_string(scope.get("self.NAME"))
                or (
                    plugin.display_name
                    if single_task_plugin and plugin.display_name != plugin.root.name
                    else None
                )
                or node.name
            )
            entry.display_name = resolved_name
            entries.append(entry)

    for call in calls:
        entry = _call_entry(reader, call, plugin=plugin)
        if entry is not None:
            entries.append(entry)
    return entries, found


def _fallback_entry(
    class_name: str, *, plugin: PluginInfo, status: str, warning: str
) -> PluginConfigEntry:
    return PluginConfigEntry(
        filename=f"{class_name}.json",
        display_name=class_name,
        metadata_source="manifest",
        status=status,
        editable=False,
        plugin_id=plugin.plugin_id,
        plugin_name=plugin.display_name,
        plugin_version=plugin.version,
        warnings=[warning],
    )


def _read_plugin(
    plugin: PluginInfo,
    *,
    known_plugins: dict[str, str],
    runtime_root: Path | None = None,
) -> tuple[list[PluginConfigEntry], set[str]]:
    folder = plugin.root
    entries: list[PluginConfigEntry] = []
    tabs: set[str] = set()
    try:
        path = _checked_descendant(folder, ("manifest.json",), file=True)
        manifest = json.loads(_read_bounded(path).decode("utf-8-sig"))
        if not isinstance(manifest, dict):
            raise ValueError("manifest.json 必须是 JSON 对象")
    except PermissionError as error:
        plugin.status = "restricted"
        plugin.warnings.append(f"无法访问插件清单 {folder}：{error}")
        return entries, tabs
    except FileNotFoundError:
        manifest = {}
        plugin.warnings.append(f"插件缺少 manifest.json：{folder}")
    except (OSError, ValueError, RecursionError) as error:
        plugin.status = "unverified"
        plugin.warnings.append(f"无法读取插件清单 {folder}：{error}")
        return entries, tabs

    manifest_id = _nonempty_string(manifest.get("file_name")) or folder.name
    plugin.display_name = (
        _nonempty_string(manifest.get("script_name"))
        or known_plugins.get(manifest_id.casefold())
        or plugin.display_name
    )
    plugin.version = _nonempty_string(manifest.get("version")) or ""

    for raw in _entry_sequence(manifest.get("custom_tabs")):
        reference = _task_reference(raw)
        filename = _filename(reference[1]) if reference is not None else None
        if filename is not None:
            tabs.add(filename.casefold())

    def record_failure(error: Exception, *, source: str, classes: set[str]) -> None:
        status = "restricted" if isinstance(error, PermissionError) else "unverified"
        if status == "restricted" or plugin.status != "restricted":
            plugin.status = status
        warning = f"无法验证插件 {plugin.display_name} 的任务源码 {source}：{error}"
        plugin.warnings.append(warning)
        for class_name in sorted(classes):
            entries.append(
                _fallback_entry(
                    class_name, plugin=plugin, status=status, warning=warning
                )
            )

    sources: dict[tuple[str, ...], set[str]] = {}
    if "tasks" in manifest and manifest["tasks"] is not None:
        raw_tasks = manifest["tasks"]
        if not isinstance(raw_tasks, list):
            record_failure(
                ValueError("tasks 必须是列表"), source="manifest.json", classes=set()
            )
        for index, raw in enumerate(_entry_sequence(raw_tasks)):
            reference = _task_reference(raw)
            if reference is None:
                record_failure(
                    ValueError("无效的任务入口"), source="manifest.json", classes=set()
                )
                continue
            module, class_name = reference
            try:
                if index >= _MAX_PLUGIN_DIR_ENTRIES:
                    raise _StaticLimitError("manifest 任务声明数超限")
                parts = _module_parts(module, plugin_folder=folder)
                if parts not in sources and len(sources) >= _MAX_PLUGIN_FILES:
                    raise _StaticLimitError("单插件任务源码文件数超限")
                sources.setdefault(parts, set()).add(class_name)
            except (ValueError, OSError) as error:
                record_failure(error, source=module, classes={class_name})
    else:
        try:
            paths = _scan_paths(folder, limit=_MAX_PLUGIN_DIR_ENTRIES)
            python_paths = [path for path in paths if path.suffix.casefold() == ".py"]
            if len(python_paths) > _MAX_PLUGIN_FILES:
                raise _StaticLimitError("单插件顶层 Python 文件数超限")
            sources = {(path.name,): set() for path in python_paths}
        except (OSError, ValueError) as error:
            record_failure(error, source=str(folder), classes=set())

    declared_total = sum(len(classes) for classes in sources.values())
    single_task_plugin = declared_total == 1

    for parts, classes in sources.items():
        source_name = "/".join(parts)
        try:
            path = _checked_descendant(folder, parts, file=True)
            source_entries, found = _source_entries(
                path,
                class_names=classes or None,
                plugin=plugin,
                runtime_root=runtime_root,
                single_task_plugin=single_task_plugin,
            )
            entries.extend(source_entries)
            missing = classes - found
            if missing:
                record_failure(
                    ValueError("源码中缺少声明的任务类"),
                    source=source_name,
                    classes=missing,
                )
        except (OSError, ValueError, SyntaxError, RecursionError, LookupError) as error:
            record_failure(error, source=source_name, classes=classes)
    return entries, tabs


def _json_names(
    directory: Path | None, *, warnings: list[str]
) -> tuple[dict[str, str], set[str], bool]:
    names: dict[str, str] = {}
    duplicates: set[str] = set()
    if directory is None:
        return names, duplicates, False
    try:
        _checked_descendant(directory, (), file=False)
        paths = _scan_paths(directory, limit=_MAX_ROOT_ENTRIES)
    except FileNotFoundError:
        return names, duplicates, False
    except (OSError, ValueError) as error:
        warnings.append(f"无法扫描 OK-NTE 配置目录 {directory}：{error}")
        return names, duplicates, False
    complete = True
    for path in paths:
        if path.suffix.casefold() != ".json":
            continue
        try:
            safe_config_file_path(directory, path.name)
            info = _path_info(path)
            if info is None or not stat.S_ISREG(info.st_mode):
                continue
        except (OSError, UnsafeConfigPathError) as error:
            complete = False
            warnings.append(f"跳过 OK-NTE 配置路径 {path}：{error}")
            continue
        key = path.name.casefold()
        if key in names:
            duplicates.add(key)
        else:
            names[key] = path.name
    return names, duplicates, complete


def _combine_plugin_entries(
    previous: PluginConfigEntry, entry: PluginConfigEntry
) -> PluginConfigEntry:
    if previous.status != "verified":
        return replace(entry, warnings=[*previous.warnings, *entry.warnings])
    if entry.status != "verified":
        return replace(previous, warnings=[*previous.warnings, *entry.warnings])
    return replace(
        previous,
        default_config=merge_oknte_config_data(
            previous.default_config, entry.default_config
        ),
        fields={**previous.fields, **entry.fields},
        warnings=[*previous.warnings, *entry.warnings],
    )


def discover_plugin_configs(
    *,
    runtime_root: Path | None,
    native_config_dir: Path | None,
    existing_quick_dir: Path | None = None,
) -> PluginConfigCatalog:
    """从插件声明和现有 JSON 文件名建立配置目录。"""
    warnings: list[str] = []
    builtin_keys = {name.casefold() for name in _BUILTIN_NAMES}
    builtin_groups = dict(_BUILTIN_GROUPS)
    claims: dict[str, dict[str, PluginConfigEntry]] = {}
    plugins: dict[str, PluginInfo] = {}
    excluded_tabs: set[str] = set()
    routine_item_labels: dict[str, str] = {
        item["id"]: item["label"] for item in DAILY_ROUTINE_ITEMS
    }
    incomplete = runtime_root is None

    if runtime_root is not None:
        dynamic_builtin_groups, known_plugins = _registry(runtime_root, warnings)
        builtin_keys.update(dynamic_builtin_groups)
        builtin_groups.update(dynamic_builtin_groups)
        for plugin_key, label in known_plugins.items():
            routine_item_labels.setdefault(plugin_key, label)
        for source in ("ok_import", "ok_tasks"):
            try:
                root = _checked_descendant(runtime_root, (source,), file=False)
                paths = _scan_paths(root, limit=_MAX_ROOT_ENTRIES)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as error:
                incomplete = True
                warnings.append(f"无法扫描插件目录 {runtime_root / source}：{error}")
                continue

            for path in paths:
                if path.name.startswith(".") or path.name == "__pycache__":
                    continue
                plugin_id = f"{source}/{path.name}"
                plugin = PluginInfo(
                    plugin_id=plugin_id,
                    root=path,
                    display_name=known_plugins.get(path.name.casefold(), path.name),
                )
                try:
                    info = _path_info(path)
                    if info is None:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        continue
                    _checked_descendant(root, (path.name,), file=False)
                    entries, tabs = _read_plugin(
                        plugin, known_plugins=known_plugins, runtime_root=runtime_root
                    )
                except (OSError, ValueError) as error:
                    plugin.status = (
                        "restricted"
                        if isinstance(error, PermissionError)
                        else "unverified"
                    )
                    plugin.warnings.append(f"无法扫描插件 {path}：{error}")
                    entries, tabs = [], set()

                plugins[plugin_id] = plugin
                routine_item_labels.setdefault(path.name, plugin.display_name)
                excluded_tabs.update(tabs)
                warnings.extend(plugin.warnings)
                incomplete |= plugin.status != "verified" or bool(plugin.warnings)
                for entry in entries:
                    key = entry.filename.casefold()
                    owners = claims.setdefault(key, {})
                    previous = owners.get(plugin_id)
                    owners[plugin_id] = (
                        _combine_plugin_entries(previous, entry)
                        if previous is not None
                        else entry
                    )

    native, native_duplicates, native_complete = _json_names(
        native_config_dir, warnings=warnings
    )
    quick, quick_duplicates, _ = _json_names(existing_quick_dir, warnings=warnings)
    entries_by_key: dict[str, PluginConfigEntry] = {}

    for key in sorted(set(claims) | native_duplicates | quick_duplicates):
        owners = claims.get(key, {})
        sample = next(iter(owners.values()), None)
        filename = (
            native.get(key) or quick.get(key) or (sample.filename if sample else key)
        )
        if _is_framework_filename(filename) or key in excluded_tabs:
            continue
        if len(owners) > 1 or key in native_duplicates or key in quick_duplicates:
            details = (
                "、".join(sorted(owners))
                if len(owners) > 1
                else "磁盘上存在仅大小写不同的文件"
            )
            warning = f"OK-NTE 配置 {filename} 归属冲突：{details}"
            warnings.append(warning)
            entries_by_key[key] = PluginConfigEntry(
                filename=filename,
                display_name=filename[:-5],
                kind="plugin" if owners else "unclassified",
                metadata_source="manifest" if owners else "json",
                status="conflict",
                editable=False,
                warnings=[warning],
                native_present=key in native,
                group=PLUGIN_CONFIG_GROUP if owners else UNCLASSIFIED_CONFIG_GROUP,
            )
        elif sample is not None and key not in builtin_keys:
            entries_by_key[key] = replace(
                sample,
                filename=filename,
                native_present=key in native,
                editable=sample.status == "verified"
                or (sample.status == "unverified" and key in native),
            )

    def _norm_stem(text: str) -> str:
        stem = text[:-5] if text.casefold().endswith(".json") else text
        if stem.casefold().endswith("task") and len(stem) > 4:
            stem = stem[:-4]
        return "".join(ch for ch in stem.casefold() if ch.isalnum())

    restricted_by_stem: dict[str, list[PluginInfo]] = {}
    for pinfo in plugins.values():
        if pinfo.status == "restricted":
            stem_key = _norm_stem(pinfo.root.name)
            if stem_key:
                restricted_by_stem.setdefault(stem_key, []).append(pinfo)

    for key in sorted(set(native) | set(quick)):
        filename = native.get(key) or quick[key]
        if (
            key in entries_by_key
            or key in builtin_keys
            or key in excluded_tabs
            or _is_framework_filename(filename)
        ):
            continue
        native_present = key in native
        unavailable = not native_present and native_complete and not incomplete
        matched_restricted = restricted_by_stem.get(_norm_stem(filename), [])
        if native_present and len(matched_restricted) == 1:
            rplug = matched_restricted[0]
            entries_by_key[key] = PluginConfigEntry(
                filename=filename,
                display_name=rplug.display_name,
                kind="plugin",
                metadata_source="json",
                status="restricted",
                editable=True,
                plugin_id=rplug.plugin_id,
                plugin_name=rplug.display_name,
                warnings=list(rplug.warnings),
                native_present=True,
            )
            continue
        entries_by_key[key] = PluginConfigEntry(
            filename=filename,
            display_name=filename[:-5],
            kind="unclassified",
            metadata_source="json",
            status="unavailable" if unavailable else "unverified",
            editable=not unavailable,
            native_present=native_present,
            group=UNCLASSIFIED_CONFIG_GROUP,
        )

    return PluginConfigCatalog(
        entries=sorted(
            entries_by_key.values(), key=lambda entry: entry.filename.casefold()
        ),
        plugins=plugins,
        routine_item_labels=routine_item_labels,
        warnings=warnings,
        builtin_keys=builtin_keys | excluded_tabs,
        builtin_groups=builtin_groups,
    )


def _infer_plugin_type(value: Any) -> str:
    types = {
        bool: "bool",
        int: "int",
        float: "float",
        list: "list",
        dict: "object",
        str: "string",
    }
    inferred = types.get(type(value), "null")
    if inferred == "string" and isinstance(value, str) and "\n" in value:
        return "multiline"
    return inferred


def _build_fields(
    data: dict[str, Any],
    *,
    metadata: dict[str, PluginFieldMeta],
    static_options: dict[str, list[JsonScalar]],
    option_labels: dict[str, str],
) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for name in dict.fromkeys((*data, *metadata, *static_options)):
        if name.startswith("_"):
            continue
        meta = metadata.get(name) or PluginFieldMeta()
        if meta.unsupported_widget:
            continue
        value = data.get(name)
        options = meta.options if meta.options is not None else static_options.get(name)
        field_type = meta.field_type or _infer_plugin_type(value)
        if options is not None and field_type != "list" and meta.field_type is None:
            field_type = "select"
        children = None
        if field_type == "object":
            children = _build_fields(
                value if isinstance(value, dict) else {},
                metadata=meta.children,
                static_options={},
                option_labels=option_labels,
            )
        item: dict[str, Any] = {
            "name": name,
            "type": field_type,
            "label": _translate(meta.label or name, option_labels),
            "description": _translate(meta.description, option_labels)
            if meta.description
            else "",
            "value": value,
            "options": options,
            "children": children,
            "itemDefinitions": None,
            "min": meta.minimum,
            "max": meta.maximum,
            "step": meta.step,
        }
        if meta.hidden:
            item["hidden"] = True
        if meta.sub_configs:
            item["subConfigs"] = meta.sub_configs
        if field_type == "list":
            list_mode = meta.list_mode or "ordered"
            item["listMode"] = list_mode
            item["allowDuplication"] = (
                meta.allow_duplication
                if meta.allow_duplication is not None
                else (list_mode != "multiple")
            )
        if field_type == "file":
            item["fileSelector"] = meta.file_selector or {
                "selectorType": "file",
                "filter": None,
            }
        fields.append(item)
    return fields


def build_plugin_fields(
    *,
    filename: str,
    data: dict[str, Any],
    catalog: PluginConfigCatalog,
    option_labels: dict[str, str],
) -> list[dict[str, Any]]:
    """按静态字段声明及当前 JSON 值生成面板字段。"""
    entry = catalog.get_entry(filename)
    static_options = next(
        (
            options
            for registered, options in SELECT_OPTIONS.items()
            if registered.casefold() == filename.casefold()
        ),
        {},
    )
    values = merge_oknte_config_data(
        entry.default_config if entry is not None else {}, data
    )
    return _build_fields(
        values,
        metadata=entry.fields if entry is not None else {},
        static_options=static_options,
        option_labels=option_labels,
    )
