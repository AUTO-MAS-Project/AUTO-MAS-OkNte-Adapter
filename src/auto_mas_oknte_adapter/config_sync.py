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

"""同步和组装 OK-NTE 账号配置。"""

from __future__ import annotations

import errno
import json
import math
import os
import shutil
import stat
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Literal

from auto_mas_core.host.utils import get_logger

from .config_schema import (
    CONFIG_GROUPS,
    DAILY_ROUTINE_TASK_FILE,
    DEFAULT_CONFIG_DATA,
    _normalize_daily_routine_items,
    merge_oknte_config_data,
    write_oknte_config_data,
)

if TYPE_CHECKING:
    from .plugin_configs import PluginConfigCatalog

logger = get_logger("OK-NTE 配置同步")

_FRAMEWORK_FILES = {
    "_ok.json",
    "app launcher.json",
    "background audio routing.json",
    "devices.json",
    "log_window.json",
    "main_window.json",
    "mcp server.json",
    "notification.json",
    "schedule_tasks_cache.json",
    "tasks_page.json",
    "template_tab.json",
    "workshop_catalog.json",
}
_BUILTIN_EDITABLE_KEYS = {
    filename.casefold()
    for filenames in CONFIG_GROUPS.values()
    for filename in filenames
}
_STATIC_DEFAULTS = {
    filename.casefold(): data for filename, data in DEFAULT_CONFIG_DATA.items()
}
_BLOCKED_STATUSES = {"conflict", "unavailable"}
_ROUTINE_FILENAME_KEY = DAILY_ROUTINE_TASK_FILE.casefold()
_ROUTINE_ITEMS_KEY = "Routine Items"


class UnsafeConfigPathError(ValueError):
    """配置路径包含无效名称、链接、目录联接或越界目标。"""


class _CorruptedConfigError(ValueError):
    """配置文件无法解析为有效 JSON 对象。"""


@dataclass(slots=True)
class ConfigSyncResult:
    updated_files: list[str] = field(default_factory=list)
    corrupted_files: list[str] = field(default_factory=list)
    corrupted_native_files: list[str] = field(default_factory=list)
    unsafe_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _FileRead:
    state: Literal["missing", "valid", "corrupted", "unsafe", "unreadable"]
    data: dict[str, Any] | None = None
    error: Exception | None = None


def _is_framework_filename(filename: str) -> bool:
    key = filename.casefold()
    return (
        key in _FRAMEWORK_FILES
        or key.endswith("tab.json")
        or (key.startswith("tasks_page_") and key.endswith(".json"))
    )


def _validate_path_component(name: str) -> None:
    if (
        not isinstance(name, str)
        or not name
        or name == "."
        or ".." in name
        or any(char in '/\\:*?"<>|' or ord(char) < 32 for char in name)
        or name.endswith((" ", "."))
        or PureWindowsPath(name).is_reserved()
    ):
        raise UnsafeConfigPathError(f"不安全的配置路径名称：{name!r}")


def _path_info(path: Path) -> os.stat_result | None:
    try:
        return path.lstat()
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise UnsafeConfigPathError(f"路径包含循环链接：{path}") from error
        raise


def _is_link_or_junction(path: Path, info: os.stat_result) -> bool:
    if stat.S_ISLNK(info.st_mode):
        return True
    reparse_tag = getattr(info, "st_reparse_tag", 0)
    if reparse_tag in {
        getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003),
        getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C),
    }:
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(path))


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except RuntimeError as error:
        raise UnsafeConfigPathError(f"无法安全解析配置路径：{path}") from error
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise UnsafeConfigPathError(f"路径包含循环链接：{path}") from error
        raise


def _check_directory(
    path: Path, *, reject_symlink: bool, allow_missing: bool
) -> None:
    info = _path_info(path)
    if info is None:
        if not allow_missing:
            raise FileNotFoundError(errno.ENOENT, "配置目录不存在", str(path))
        return

    if _is_link_or_junction(path, info):
        if reject_symlink:
            raise UnsafeConfigPathError(f"配置目录是符号链接或目录联接：{path}")
        info = path.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise UnsafeConfigPathError(f"配置目录路径指向非目录：{path}")


def _checked_descendant(
    root: Path, parts: tuple[str, ...], *, file: bool
) -> Path:
    """验证静态扫描根下的每一级路径，并要求目标存在。"""
    _check_directory(root, reject_symlink=True, allow_missing=False)
    resolved_root = _resolved(root)
    current = root
    for index, component in enumerate(parts):
        _validate_path_component(component)
        current = current / component
        info = _path_info(current)
        if info is None:
            raise FileNotFoundError(errno.ENOENT, "配置路径不存在", str(current))
        if _is_link_or_junction(current, info):
            raise UnsafeConfigPathError(f"配置路径是符号链接或目录联接：{current}")
        expected_file = file and index == len(parts) - 1
        if expected_file and not stat.S_ISREG(info.st_mode):
            raise UnsafeConfigPathError(f"配置路径指向非普通文件：{current}")
        if not expected_file and not stat.S_ISDIR(info.st_mode):
            raise UnsafeConfigPathError(f"配置路径指向非目录：{current}")
    if file and not parts:
        raise UnsafeConfigPathError(f"配置文件路径缺少文件名：{root}")
    if not _resolved(current).is_relative_to(resolved_root):
        raise UnsafeConfigPathError(f"配置路径越出扫描目录：{current}")
    return current


def safe_config_file_path(
    config_dir: Path, filename: str, *, reject_dir_symlink: bool = True
) -> Path:
    """校验配置目录和文件，并返回保留实际文件名的路径。"""
    _validate_path_component(filename)
    _check_directory(
        config_dir, reject_symlink=reject_dir_symlink, allow_missing=True
    )
    target = config_dir / filename
    info = _path_info(target)
    if info is not None:
        if _is_link_or_junction(target, info):
            raise UnsafeConfigPathError(f"配置文件是符号链接或目录联接：{target}")
        if not stat.S_ISREG(info.st_mode):
            raise UnsafeConfigPathError(f"配置路径指向非普通文件：{target}")
    if not _resolved(target).is_relative_to(_resolved(config_dir)):
        raise UnsafeConfigPathError(f"配置文件越出配置目录：{target}")
    return target


def _reject_json_constant(value: str) -> Any:
    raise _CorruptedConfigError(f"JSON 中包含无效数值 {value}")


def _parse_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise _CorruptedConfigError(f"JSON 数值超出可表示范围：{value}")
    return number


def _read_config(path: Path | None) -> _FileRead:
    if path is None:
        return _FileRead("missing")
    try:
        path = safe_config_file_path(path.parent, path.name)
        with path.open(encoding="utf-8-sig") as source:
            data = json.load(
                source,
                parse_constant=_reject_json_constant,
                parse_float=_parse_json_float,
            )
        if not isinstance(data, dict):
            raise _CorruptedConfigError("配置文件的根值必须是 JSON 对象")
        return _FileRead("valid", data=data)
    except FileNotFoundError:
        return _FileRead("missing")
    except UnsafeConfigPathError as error:
        return _FileRead("unsafe", error=error)
    except (ValueError, RecursionError) as error:
        return _FileRead("corrupted", error=error)
    except OSError as error:
        return _FileRead("unreadable", error=error)


def _same_json(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(
        right, sort_keys=True, ensure_ascii=False
    )


def _merge_config(
    lower: dict[str, Any], higher: dict[str, Any], *, filename: str
) -> dict[str, Any]:
    result = merge_oknte_config_data(lower, higher)
    if filename.casefold() == _ROUTINE_FILENAME_KEY:
        current = result.get(_ROUTINE_ITEMS_KEY)
        if isinstance(current, list):
            result[_ROUTINE_ITEMS_KEY] = _normalize_daily_routine_items(
                current, extra_items=lower.get(_ROUTINE_ITEMS_KEY)
            )
    return result


def _group_json_names(directory: Path | None) -> dict[str, list[str]]:
    """按 Windows 名称语义索引实际文件名，交由读写入口逐个校验。"""
    if directory is None:
        return {}
    try:
        _check_directory(directory, reject_symlink=True, allow_missing=False)
        with os.scandir(directory) as entries:
            result: dict[str, list[str]] = {}
            for entry in entries:
                key = entry.name.casefold()
                if key.endswith(".json"):
                    result.setdefault(key, []).append(entry.name)
            return result
    except FileNotFoundError:
        return {}


def _record_sync_issue(
    result: ConfigSyncResult,
    *,
    filename: str,
    path: Path | None,
    read: _FileRead,
    native: bool,
) -> None:
    if read.state in {"missing", "valid"}:
        return
    names: list[str] | None = None
    if read.state == "unsafe":
        names = result.unsafe_files
        detail = "路径不安全"
    elif read.state == "corrupted":
        names = result.corrupted_native_files if native else result.corrupted_files
        detail = "原生配置损坏" if native else "面板配置损坏"
    else:
        detail = "无法读取原生配置" if native else "无法读取面板配置"
    if names is not None and filename not in names:
        names.append(filename)
    result.warnings.append(f"{detail} {path or filename}：{read.error}")


def sync_quick_config(
    *,
    quick_dir: Path,
    native_dir: Path | None,
    catalog: PluginConfigCatalog,
    file_mode_filename: str | None = None,
) -> ConfigSyncResult:
    """用已验证的来源补齐账号面板配置。"""
    result = ConfigSyncResult()
    explicit = file_mode_filename is not None
    candidates = {name.casefold(): name for name in catalog.editable_filenames()}
    if file_mode_filename is not None:
        try:
            _validate_path_component(file_mode_filename)
        except UnsafeConfigPathError as error:
            _record_sync_issue(
                result,
                filename=file_mode_filename,
                path=None,
                read=_FileRead("unsafe", error=error),
                native=False,
            )
            return result
        candidates = {file_mode_filename.casefold(): file_mode_filename}

    indexes: list[dict[str, list[str]]] = []
    directory_failed = False
    for directory, is_native in ((quick_dir, False), (native_dir, True)):
        try:
            indexes.append(_group_json_names(directory))
        except (OSError, UnsafeConfigPathError) as error:
            directory_failed = True
            state: Literal["unsafe", "unreadable"] = (
                "unsafe" if isinstance(error, UnsafeConfigPathError) else "unreadable"
            )
            if candidates:
                for filename in sorted(candidates.values(), key=str.casefold):
                    _record_sync_issue(
                        result,
                        filename=filename,
                        path=directory,
                        read=_FileRead(state, error=error),
                        native=is_native,
                    )
            else:
                result.warnings.append(f"无法访问配置目录 {directory}：{error}")
    if directory_failed:
        return result
    quick_names, native_names = indexes

    for key, filename in sorted(candidates.items()):
        if _is_framework_filename(filename):
            continue
        entry = catalog.get_entry(filename)
        if entry is not None and entry.status in _BLOCKED_STATUSES:
            if entry.warnings:
                result.warnings.extend(entry.warnings)
            continue
        panel_matches = quick_names.get(key, [])
        native_matches = native_names.get(key, [])
        if len(panel_matches) > 1 or len(native_matches) > 1:
            _record_sync_issue(
                result,
                filename=filename,
                path=None,
                read=_FileRead(
                    "unsafe", error=UnsafeConfigPathError("存在仅大小写不同的配置文件")
                ),
                native=False,
            )
            continue
        if (
            not explicit
            and key not in _BUILTIN_EDITABLE_KEYS
            and entry is None
        ):
            continue
        quick_name = (panel_matches or native_matches or [filename])[0]
        native_name = (native_matches or [filename])[0]
        panel_path = quick_dir / quick_name
        native_path = native_dir / native_name if native_dir is not None else None
        panel = _read_config(panel_path)
        native = _read_config(native_path)
        _record_sync_issue(
            result, filename=quick_name, path=panel_path, read=panel, native=False
        )
        _record_sync_issue(
            result, filename=native_name, path=native_path, read=native, native=True
        )

        if panel.state not in {"missing", "valid"}:
            continue
        if native.state not in {"missing", "valid"}:
            continue
        plugin_defaults = (
            entry.default_config
            if entry is not None
            and entry.kind == "plugin"
            and entry.status == "verified"
            and entry.metadata_source == "ast"
            else {}
        )
        if panel.state == "missing" and native.state != "valid" and not plugin_defaults:
            continue
        try:
            merged = deepcopy(_STATIC_DEFAULTS.get(key, plugin_defaults))
            if native.data is not None:
                merged = _merge_config(merged, native.data, filename=filename)
            if panel.data is not None:
                merged = _merge_config(merged, panel.data, filename=filename)
                if _same_json(merged, panel.data):
                    continue
            path = safe_config_file_path(quick_dir, quick_name)
            write_oknte_config_data(path, merged)
        except UnsafeConfigPathError as error:
            _record_sync_issue(
                result,
                filename=quick_name,
                path=panel_path,
                read=_FileRead("unsafe", error=error),
                native=False,
            )
        except (OSError, RecursionError, ValueError) as error:
            result.warnings.append(f"无法同步面板配置 {panel_path}：{error}")
        else:
            result.updated_files.append(quick_name)

    return result


def _copy_config_bytes(source: Path, target: Path) -> None:
    """在目标目录内写入临时文件，再原子替换。"""
    source = safe_config_file_path(source.parent, source.name)
    target = safe_config_file_path(target.parent, target.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target = safe_config_file_path(target.parent, target.name)
    temporary: Path | None = None
    try:
        with source.open("rb") as input_file:
            with NamedTemporaryFile(
                mode="wb",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as output_file:
                temporary = Path(output_file.name)
                shutil.copyfileobj(input_file, output_file)
        target = safe_config_file_path(target.parent, target.name)
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _directory_files(directory: Path | None) -> dict[tuple[str, ...], Path]:
    """收集原样复制的基线文件，跳过链接和不明确的 Windows 路径。"""
    if directory is None:
        return {}
    try:
        _checked_descendant(directory, (), file=False)
    except FileNotFoundError:
        return {}
    except UnsafeConfigPathError as error:
        logger.warning(f"跳过 OK-NTE 配置目录 {directory}：{error}")
        return {}

    files: dict[tuple[str, ...], Path] = {}
    pending: list[tuple[Path, tuple[str, ...]]] = [(directory, ())]
    while pending:
        current, prefix = pending.pop()
        with os.scandir(current) as children:
            groups: dict[str, list[str]] = {}
            for child in children:
                groups.setdefault(child.name.casefold(), []).append(child.name)
        for key, names in sorted(groups.items()):
            if len(names) > 1:
                logger.warning(
                    f"跳过 OK-NTE 配置路径 {current} 下大小写冲突的条目：{names}"
                )
                continue
            name = names[0]
            parts = (*prefix, name)
            path = directory.joinpath(*parts)
            try:
                _validate_path_component(name)
                info = _path_info(path)
                if info is None:
                    continue
                if stat.S_ISDIR(info.st_mode):
                    _checked_descendant(directory, parts, file=False)
                    pending.append((path, parts))
                else:
                    _checked_descendant(directory, parts, file=True)
                    files[tuple(part.casefold() for part in (*prefix, key))] = path
            except FileNotFoundError:
                continue
            except UnsafeConfigPathError as error:
                logger.warning(f"跳过 OK-NTE 配置路径 {path}：{error}")
    return files


def _stage_destination(destination: Path, relative: Path) -> Path:
    """校验暂存树的每级目录，在需要时创建目录。"""
    _check_directory(destination, reject_symlink=True, allow_missing=True)
    parent = destination
    for part in relative.parts[:-1]:
        _validate_path_component(part)
        parent = parent / part
        _check_directory(parent, reject_symlink=True, allow_missing=True)
    target = safe_config_file_path(parent, relative.name)
    if not _resolved(target).is_relative_to(_resolved(destination)):
        raise UnsafeConfigPathError(f"配置暂存路径越界：{target}")
    return target


def _quick_allowed(
    filename: str,
    *,
    catalog: PluginConfigCatalog,
    native_present: bool,
    explicit: bool,
) -> bool:
    if _is_framework_filename(filename):
        return False
    key = filename.casefold()
    entry = catalog.get_entry(filename)
    if entry is not None and entry.status in _BLOCKED_STATUSES:
        return False
    if key in _BUILTIN_EDITABLE_KEYS:
        return True
    if entry is None:
        return explicit
    if entry.kind == "unclassified":
        return native_present
    return entry.kind == "plugin" and (
        entry.status == "verified"
        or (entry.status in {"unverified", "restricted"} and native_present)
    )


def _prepare_json(
    *,
    native_file: Path | None,
    base_file: Path | None,
    quick_file: Path | None,
    filename: str,
    destination_file: Path,
) -> bool:
    native = _read_config(native_file)
    base = _read_config(base_file)
    quick = _read_config(quick_file)
    for role, path, read in (
        ("原生基线", native_file, native),
        ("基础来源", base_file, base),
        ("面板覆写", quick_file, quick),
    ):
        if read.state not in {"missing", "valid"}:
            logger.warning(f"跳过 OK-NTE {role}配置 {path}：{read.error}")

    merged: dict[str, Any] | None = None
    for read in (native, base):
        if read.data is not None:
            merged = _merge_config(
                merged if merged is not None else {}, read.data, filename=filename
            )

    if quick.data is not None and (
        merged is not None or (native.state == "missing" and base.state == "missing")
    ):
        merged = _merge_config(
            merged if merged is not None else {}, quick.data, filename=filename
        )
    if merged is None:
        return False

    try:
        target = safe_config_file_path(destination_file.parent, destination_file.name)
        current = _read_config(target)
        if current.state == "unsafe":
            logger.warning(f"跳过 OK-NTE 暂存配置 {target}：{current.error}")
            return False
        if current.data is None or not _same_json(current.data, merged):
            write_oknte_config_data(target, merged)
    except UnsafeConfigPathError as error:
        logger.warning(f"跳过 OK-NTE 暂存配置 {destination_file}：{error}")
        return False
    return True


def prepare_config_directory(
    *,
    native_baseline: Path | None,
    base_dir: Path | None,
    quick_dir: Path | None,
    catalog: PluginConfigCatalog,
    destination: Path,
) -> set[str]:
    """在暂存目录组装原生基线、基础配置及允许下发的面板覆写。"""
    _check_directory(destination, reject_symlink=True, allow_missing=True)
    native = _directory_files(native_baseline)
    base = _directory_files(base_dir)
    try:
        quick_names = _group_json_names(quick_dir)
    except (OSError, UnsafeConfigPathError) as error:
        logger.warning(f"无法访问 OK-NTE 面板配置目录 {quick_dir}：{error}")
        quick_names = {}

    keys = set(native) | set(base)
    for key, matches in quick_names.items():
        if len(matches) > 1:
            logger.warning(f"跳过 OK-NTE 面板中大小写冲突的配置：{matches}")
            continue
        if _quick_allowed(
            matches[0], catalog=catalog, native_present=(key,) in native, explicit=False
        ):
            keys.add((key,))

    destination.mkdir(parents=True, exist_ok=True)
    managed: set[str] = set()
    for key in sorted(keys):
        native_file, base_file = native.get(key), base.get(key)
        quick_matches = quick_names.get(key[0], []) if len(key) == 1 else []
        if native_file is not None and native_baseline is not None:
            relative = native_file.relative_to(native_baseline)
        elif base_file is not None and base_dir is not None:
            relative = base_file.relative_to(base_dir)
        elif len(quick_matches) == 1:
            relative = Path(quick_matches[0])
        else:
            continue

        filename = relative.name
        allowed = (
            len(key) == 1
            and key[0].endswith(".json")
            and _quick_allowed(
                filename,
                catalog=catalog,
                native_present=native_file is not None,
                explicit=False,
            )
        )
        try:
            target = _stage_destination(destination, relative)
            if allowed:
                quick_file = (
                    quick_dir / quick_matches[0]
                    if quick_dir is not None and len(quick_matches) == 1
                    else None
                )
                if _prepare_json(
                    native_file=native_file,
                    base_file=base_file,
                    quick_file=quick_file,
                    filename=filename,
                    destination_file=target,
                ):
                    managed.add(filename)
                elif native_file is not None:
                    _copy_config_bytes(native_file, target)
            else:
                source = base_file if base_file is not None else native_file
                if source is not None:
                    _copy_config_bytes(source, target)
        except UnsafeConfigPathError as error:
            logger.warning(f"跳过 OK-NTE 暂存配置 {relative}：{error}")
    return managed


def prepare_config_file(
    *,
    native_baseline_file: Path | None,
    base_file: Path | None,
    quick_file: Path | None,
    filename: str,
    catalog: PluginConfigCatalog,
    destination_file: Path,
) -> bool:
    """按用户选择的单文件模式组装配置。"""
    _validate_path_component(filename)
    entry = catalog.get_entry(filename)
    if _is_framework_filename(filename) or (
        entry is not None and entry.status in _BLOCKED_STATUSES
    ):
        return False
    native_present = False
    if native_baseline_file is not None:
        try:
            safe_config_file_path(
                native_baseline_file.parent, native_baseline_file.name
            )
            native_present = _path_info(native_baseline_file) is not None
        except UnsafeConfigPathError as error:
            logger.warning(f"跳过 OK-NTE 原生基线 {native_baseline_file}：{error}")
    if not _quick_allowed(
        filename, catalog=catalog, native_present=native_present, explicit=True
    ):
        quick_file = None
    return _prepare_json(
        native_file=native_baseline_file,
        base_file=base_file,
        quick_file=quick_file,
        filename=filename,
        destination_file=destination_file,
    )


def write_managed_configs(
    *, source_dir: Path, target_dir: Path, filenames: Iterable[str]
) -> list[str]:
    """将已受管的有效 JSON 原子写回配置目录。"""
    try:
        source_names = _group_json_names(source_dir)
        target_names = _group_json_names(target_dir)
    except (OSError, UnsafeConfigPathError) as error:
        logger.warning(f"无法访问 OK-NTE 受管配置目录：{error}")
        return []

    written: list[str] = []
    seen: set[str] = set()
    for filename in filenames:
        try:
            _validate_path_component(filename)
            key = filename.casefold()
            if (
                key in seen
                or not key.endswith(".json")
                or _is_framework_filename(filename)
            ):
                continue
            seen.add(key)
            source_matches = source_names.get(key, [])
            target_matches = target_names.get(key, [])
            if len(source_matches) > 1 or len(target_matches) > 1:
                raise UnsafeConfigPathError("存在仅大小写不同的配置文件")
            if not source_matches:
                continue

            source = safe_config_file_path(source_dir, source_matches[0])
            target = safe_config_file_path(
                target_dir, (target_matches or source_matches)[0]
            )
            read = _read_config(source)
            if read.data is None:
                if read.state != "missing":
                    logger.warning(f"跳过 OK-NTE 受管配置回写 {source}：{read.error}")
                continue
            current = _read_config(target)
            if current.state in {"unsafe", "unreadable"}:
                logger.warning(f"跳过 OK-NTE 受管配置回写 {target}：{current.error}")
                continue
            if current.data is not None and _same_json(current.data, read.data):
                continue
            target = safe_config_file_path(target_dir, target.name)
            write_oknte_config_data(target, read.data)
            written.append(target.name)
        except (OSError, UnsafeConfigPathError, RecursionError) as error:
            logger.warning(f"跳过 OK-NTE 受管配置回写 {filename!r}：{error}")
    return written
