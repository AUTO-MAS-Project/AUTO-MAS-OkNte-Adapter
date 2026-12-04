import type { PluginPanelContext } from '@auto-mas/host'

export function translateEditorLabel(panel: PluginPanelContext, key: string, params: Record<string, string | number> = {}) {
  // 依赖 panel.locale 保证语言切换时响应式刷新
  void panel.locale.value
  const isConfig = key.startsWith('config.')
  const localKey = isConfig
    ? key.includes('.options.')
      ? key
      : key + '.label'
    : 'panel.' + key
  const hostKey = isConfig ? localKey.slice('config.'.length) : localKey
  const translated = panel.t(hostKey, Object.keys(params).length ? params : undefined)
  // 宿主对缺失词条原样回传键名，此时退回调用方提供的键
  if (!translated || translated === hostKey) return key
  return translated.replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
}
