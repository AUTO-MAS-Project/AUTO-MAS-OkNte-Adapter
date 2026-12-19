# Changelog

## [1.0.0b1]

- 适配宿主 SDK `5.10.0b2.dev5`。

## [Unreleased]

### Fixed
- 对齐 ok-nte v1.5.16+ 的日常领取结果。活跃度奖励已领取时在成功报告中标注，找不到领取框导致的任务失败会计入失败汇总。
- 修复同一轮日常多个子任务失败时仅显示首个失败项的问题，改为汇总展示全部失败项并将影院约会后置。
- 修复启动浮层或过场遮罩导致账号切换过早点击失败的问题，并加固退出确认、选号与登录按钮的 OCR 区域判定。
- 修复代理任务报告推送时因接口参数不匹配导致失败通知无法发出的问题，并同步账号完成明细与跳过原因记录。
- 修复日志监控回调缺少停滞超时判断导致运行状态异常中断的问题，并隔离每轮重试的日志监控状态。
- 仅影院约会因不可重试原因失败时停止重跑整轮日常，并显示简短的失败详情。

## [0.1.1] - 2026-12-02

- 原生配置由托管或账号的配置操作触发。

## [0.1.0] - 2026-11-28

### Added
- Migrate OK-NTE specialized adapter (`OkNteConfig`, `OkNteUserConfig`, `OkNtePlanConfig`, runtime execution, backup/restore, desktop session actions, and HTTP APIs) into standalone plugin `auto-mas-oknte-adapter`.
- Add OK-NTE third-party plugin configuration discovery (`plugin_configs.py`), safe quick-config synchronization (`config_sync.py`), and read-only fallback hints when upstream plugin source is inaccessible.
- Ship built 3-layer `PluginBlock` panels (`script`, `user`, `plan`) and trilingual i18n catalogs (`zh-CN`, `en-US`, `ja-JP`).
