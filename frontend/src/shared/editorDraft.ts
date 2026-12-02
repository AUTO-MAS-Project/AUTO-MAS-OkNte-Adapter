import { computed, ref } from 'vue'
import type { ConfigBatch, EditorDetail } from '../features/user/editorTypes'
import { deleteNestedJsonPatch, setNestedJsonPatch, type JsonValue } from './configTypes'

export function useEditorDraft() {
  const changes = ref<ConfigBatch>({})
  const invalid = ref<Record<string, Record<string, string>>>({})
  const hasInvalid = computed(() => Object.values(invalid.value).some(file => Object.keys(file).length > 0))

  function change(file: string, path: string[], value: JsonValue) {
    changes.value[file] = setNestedJsonPatch(changes.value[file] ?? {}, path, value)
  }

  function inherit(file: string, path: string[]) {
    const next = deleteNestedJsonPatch(changes.value[file] ?? {}, path)
    if (Object.keys(next).length) changes.value[file] = next
    else delete changes.value[file]
    for (const key of Object.keys(invalid.value[file] ?? {})) {
      const invalidPath = JSON.parse(key) as string[]
      if (path.every((name, index) => invalidPath[index] === name)) delete invalid.value[file][key]
    }
  }

  function markInvalid(file: string, path: string[], text?: string) {
    const key = JSON.stringify(path)
    if (text === undefined) {
      if (invalid.value[file]) delete invalid.value[file][key]
    } else {
      (invalid.value[file] ??= {})[key] = text
    }
  }

  function reset(detail?: EditorDetail) {
    const next: ConfigBatch = {}
    for (const file of detail?.files ?? []) {
      if (file.overrides && Object.keys(file.overrides).length) next[file.filename] = file.overrides
    }
    changes.value = next
    invalid.value = {}
  }

  return { changes, invalid, hasInvalid, change, inherit, markInvalid, reset }
}
