type HostControls = Partial<
  Pick<
    typeof import('@auto-mas/controls'),
    'resolvePluginPopupContainer' | 'DEFAULT_DROPDOWN_LIST_HEIGHT'
  >
>

const { __AUTO_MAS_HOST__: host } = globalThis as typeof globalThis & {
  __AUTO_MAS_HOST__?: { controls?: HostControls }
}

export const selectPopupProps = {
  listHeight: host?.controls?.DEFAULT_DROPDOWN_LIST_HEIGHT ?? 256,
  getPopupContainer:
    host?.controls?.resolvePluginPopupContainer ??
    ((trigger?: HTMLElement) =>
      (trigger?.closest('.mas-plugin-root') as HTMLElement | null) ?? document.body),
}
