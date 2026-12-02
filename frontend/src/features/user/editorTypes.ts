import type { ConfigFile, JsonValue } from '../../shared/configTypes'

export type EditorFileData = Record<string, JsonValue>

export type ConfigBatch = Record<string, EditorFileData>

export type EditorFile = ConfigFile & { baseData?: EditorFileData; overrides?: EditorFileData }

export type EditorDetail = {
  files: EditorFile[]
  optionLabels: Record<string, string>
  warnings: string[]
}
