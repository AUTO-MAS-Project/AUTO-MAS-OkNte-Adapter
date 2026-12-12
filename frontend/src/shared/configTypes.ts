export type JsonPrimitive = string | number | boolean | null
export type JsonValue = JsonPrimitive | JsonValue[] | { [key: string]: JsonValue }

export interface RoutineItemDefinition {
  id: string
  label: string
  exclusiveGroup?: string | null
  defaultEnabled?: boolean
  builtin?: boolean
}

export interface RoutineItemValue {
  id: string
  enabled: boolean
  [key: string]: JsonValue
}

export interface SubConfigRule {
  value: JsonValue
  fields: string[]
}

export interface FileSelectorSpec {
  selectorType: 'file' | 'folder'
  filter?: string
}

export interface ConfigSourceInfo {
  kind: 'builtin' | 'plugin' | 'unclassified' | 'unavailable'
  pluginId: string | null
  pluginName: string | null
  pluginVersion?: string
  metadataSource: 'builtin' | 'ast' | 'manifest' | 'json'
  status: 'verified' | 'unverified' | 'restricted' | 'conflict' | 'unavailable'
  warnings?: string[]
}

export interface ConfigField {
  name: string
  type: string
  label: string
  description: string
  value: JsonValue | undefined
  defaultValue?: JsonValue
  options: JsonPrimitive[] | null
  listMode?: 'multiple' | 'ordered' | null
  allowDuplication?: boolean
  hidden?: boolean
  subConfigs?: SubConfigRule[] | null
  fileSelector?: FileSelectorSpec | null
  children?: ConfigField[] | null
  itemDefinitions?: RoutineItemDefinition[] | null
  min: number | null
  max: number | null
  step: number | null
}

export interface ConfigFile {
  filename: string
  displayName: string
  group: string
  taskIndex: number | null
  fieldCount: number
  fields: ConfigField[]
  currentData: Record<string, JsonValue>
  parseError?: boolean
  editable?: boolean
  source?: ConfigSourceInfo | null
}

function valuesMatch(ruleValue: JsonValue, currentValue: JsonValue | undefined): boolean {
  if (Array.isArray(currentValue)) {
    return currentValue.some(item => valuesMatch(ruleValue, item))
  }
  if (ruleValue === currentValue) {
    return true
  }
  return JSON.stringify(ruleValue) === JSON.stringify(currentValue)
}

/**
 * 依据同层字段的 `subConfigs` 规则计算指定字段当前是否可见。
 * 与 ok-script `config_visibility` 保持一致：父字段隐藏或值不匹配时子字段隐藏，但保留其配置值。
 */
export function isFieldVisibleInScope(
  fieldName: string,
  siblingFields: ConfigField[],
  getValue: (name: string) => JsonValue | undefined
): boolean {
  const fieldByName = new Map(siblingFields.map(field => [field.name, field]))

  const checkVisible = (targetName: string, visiting: Set<string>): boolean => {
    const target = fieldByName.get(targetName)
    if (!target || target.hidden) return false
    if (visiting.has(targetName)) return false

    const nextVisiting = new Set(visiting)
    nextVisiting.add(targetName)

    for (const parent of siblingFields) {
      if (!parent.subConfigs || parent.subConfigs.length === 0) continue
      const controlled = parent.subConfigs.some(rule => rule.fields.includes(targetName))
      if (!controlled) continue

      if (!checkVisible(parent.name, nextVisiting)) {
        return false
      }
      const parentValue = getValue(parent.name)
      const matched = parent.subConfigs.some(
        rule => rule.fields.includes(targetName) && valuesMatch(rule.value, parentValue)
      )
      if (!matched) {
        return false
      }
    }

    return true
  }

  return checkVisible(fieldName, new Set())
}

export function isPlainJsonObject(value: unknown): value is Record<string, JsonValue> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

export function mergeJsonPatch(
  base: Record<string, JsonValue>,
  patch: Record<string, JsonValue>
): Record<string, JsonValue> {
  const next: Record<string, JsonValue> = { ...base }
  for (const [key, value] of Object.entries(patch)) {
    next[key] =
      isPlainJsonObject(next[key]) && isPlainJsonObject(value)
        ? mergeJsonPatch(next[key], value)
        : value
  }
  return next
}

export function readJsonPath(
  root: Record<string, JsonValue> | undefined,
  path: string[]
): JsonValue | undefined {
  let cursor: JsonValue | undefined = root
  for (const segment of path) {
    if (!isPlainJsonObject(cursor) || !(segment in cursor)) {
      return undefined
    }
    cursor = cursor[segment]
  }
  return cursor
}

export function setNestedJsonPatch(
  target: Record<string, JsonValue>,
  path: string[],
  value: JsonValue
): Record<string, JsonValue> {
  const [head, ...rest] = path
  if (rest.length === 0) {
    return { ...target, [head]: value }
  }
  const existingChild = isPlainJsonObject(target[head]) ? target[head] : {}
  return {
    ...target,
    [head]: setNestedJsonPatch(existingChild, rest, value),
  }
}

export function deleteNestedJsonPatch(
  target: Record<string, JsonValue>,
  path: string[]
): Record<string, JsonValue> {
  const [head, ...rest] = path
  if (!(head in target)) return target
  if (rest.length === 0) {
    const next = { ...target }
    delete next[head]
    return next
  }
  const existingChild = target[head]
  if (!isPlainJsonObject(existingChild)) return target
  const nextChild = deleteNestedJsonPatch(existingChild, rest)
  const next = { ...target }
  if (Object.keys(nextChild).length === 0) {
    delete next[head]
  } else {
    next[head] = nextChild
  }
  return next
}
