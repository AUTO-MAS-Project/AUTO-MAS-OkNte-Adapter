# AUTO-MAS OK-NTE Adapter

AUTO-MAS 的 OK-NTE（《异环》/ ok-script）专项适配插件（`oknte_adapter`）。

## 能力概述

- 接管 `OkNteConfig`、`OkNteUserConfig`、`OkNtePlanConfig` 托管、账号与计划表配置，兼容历史 `UserData`、`LaunchMode` 与关闭策略迁移。
- 支持自动代理（`AUTO_PROXY`）、原生配置会话（`SCRIPT_CONFIG`）、只读备份查看（`SCRIPT_VIEW`）及 Windows 桌面分身动作。
- 支持 OK-NTE 任务与第三方插件动态配置识别（`插件配置` 分组、静态 AST 字段元信息提取、受限/只读降级提示与安全同步）。
- 随 wheel 交付符合宿主 CSP 的托管 / 账号 / 计划三页 `PluginBlock` 定制界面与中英日三语词表。

## 本地联调

将该仓库置于主仓 `plugins/oknte_adapter` 后，在主仓根目录运行：

```powershell
$env:AUTO_MAS_HOST_SOURCE = (Get-Location).Path
$env:PYTHONPATH = "$((Get-Location).Path);$((Get-Location).Path)\plugins\oknte_adapter\src"
uv run --no-sync python -m pytest plugins/oknte_adapter/tests/ -v
```
