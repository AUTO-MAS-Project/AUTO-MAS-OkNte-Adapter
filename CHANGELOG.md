# Changelog

## [Unreleased]

### Added
- Provide the OK-NTE icon in the plugin marketplace.

## [0.1.0] - 2026-11-28

### Added
- Migrate OK-NTE specialized adapter (`OkNteConfig`, `OkNteUserConfig`, `OkNtePlanConfig`, runtime execution, backup/restore, desktop session actions, and HTTP APIs) into standalone plugin `auto-mas-oknte-adapter`.
- Add OK-NTE third-party plugin configuration discovery (`plugin_configs.py`), safe quick-config synchronization (`config_sync.py`), and read-only fallback hints when upstream plugin source is inaccessible.
- Ship built 3-layer `PluginBlock` panels (`script`, `user`, `plan`) and trilingual i18n catalogs (`zh-CN`, `en-US`, `ja-JP`).
