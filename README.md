<!-- auto-mas:i18n
{
  "display_name_i18n": {"de_DE":"ok-nte-Adapter","sv_SE":"ok-nte-adapter","zh_TW":"ok-nte 專項","zh_CN":"ok-nte 专项","en":"ok-nte adapter","ja":"ok-nte アダプター"},
  "description_i18n": {"de_DE":"Verwaltet ok-nte-Instanzen und -Konten in AUTO-MAS.","sv_SE":"Hantera ok-nte-instanser och -konton i AUTO-MAS.","zh_TW":"在 AUTO-MAS 中管理 ok-nte 託管與帳號。","zh_CN":"在 AUTO-MAS 中管理 ok-nte 托管与账号。","en":"Manage ok-nte instances and accounts in AUTO-MAS.","ja":"AUTO-MAS で ok-nte の実行設定とアカウントを管理します。"},
  "tags_i18n": {"de_DE":["Neverness to Everness","Skriptadapter"],"sv_SE":["Neverness to Everness","Skriptadapter"],"zh_TW":["異環","腳本轉接"],"zh_CN":["异环","脚本适配"],"en":["Neverness to Everness","Script adapter"],"ja":["Neverness to Everness","スクリプト"]}
}
-->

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
