import type { PluginPanelConfig } from '@auto-mas/host'
import type { JsonValue } from '../../shared/configTypes'

export const ROUTINE_FILE = 'DailyRoutineTask.json'
export const CONFIGS_FILE = 'DailyRoutineTaskConfigs.json'
export const ANOMALY_IDS = ['daily_anomaly', 'daily_anomaly_hunter'] as const
export const WEEKLY_ITEM = 'anomaly_pilgrimage'

/** 一天的覆写：文件名 → 该文件的字段分组，与 `Config` 的单日切片同形。 */
export type PlanConfigs = Record<string, Record<string, JsonValue>>
/** 单个配置文件的分组。 */
export type ConfigGroup = Record<string, JsonValue>
export type RoutineItem = { id: string; enabled: boolean }
/** 计划槽位对应的上游「每周开始运行日」取值，用于补齐异象巡礼的显式覆写默认值。 */
export const WEEKDAY_START: Record<string, string> = {
  Monday: '周一',
  Tuesday: '周二',
  Wednesday: '周三',
  Thursday: '周四',
  Friday: '周五',
  Saturday: '周六',
  Sunday: '周日',
}

export function isObject(value: unknown): value is ConfigGroup {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

/** 取计划中某个配置文件的分组；缺失或类型不符时返回空对象。 */
export function fileGroup(configs: PlanConfigs, filename: string): ConfigGroup {
  const group = configs[filename]
  return isObject(group) ? group : {}
}

/** 深拷贝计划覆写，避免原地改写宿主响应式配置文档。 */
function cloneConfigs(configs: PlanConfigs): PlanConfigs {
  return JSON.parse(JSON.stringify(configs)) as PlanConfigs
}

/** 取某一天的覆写；槽位以星期、`ALL` 或 `DayN` 分组保存。 */
export function planConfigs(config: PluginPanelConfig, day: string): PlanConfigs {
  const key = config[day]?.Key
  if (!isObject(key)) return {}
  const configs = key.Configs
  return isObject(configs) ? (configs as PlanConfigs) : {}
}

export function routineItems(configs: PlanConfigs): RoutineItem[] {
  const raw = fileGroup(configs, ROUTINE_FILE)['Routine Items']
  if (!Array.isArray(raw)) return []
  return raw.flatMap<RoutineItem>(item =>
    isObject(item) && typeof item.id === 'string'
      ? [{ id: item.id, enabled: item.enabled === true }]
      : []
  )
}

function isAnomaly(id: string): boolean {
  return (ANOMALY_IDS as readonly string[]).includes(id)
}

/** 当前生效的异象体力任务；两项都启用或都未启用时没有唯一任务。 */
export function activityOf(configs: PlanConfigs): string | undefined {
  return routineItems(configs).find(item => item.enabled && isAnomaly(item.id))?.id
}

export function anomalyTask(configs: PlanConfigs): ConfigGroup {
  const task = activityOf(configs)
  if (!task) return {}
  const group = fileGroup(configs, CONFIGS_FILE)[task]
  return isObject(group) ? group : {}
}

/**
 * 体力任务列取值：具体任务 id、`__off`（显式停用）、`__custom`（覆写无法归一成单选），
 * 未覆写时返回 undefined 表示继承账号侧设置。
 */
export function staminaValue(configs: PlanConfigs): string | undefined {
  const overrides = routineItems(configs).filter(item => isAnomaly(item.id))
  const task = activityOf(configs)
  const anomaly = fileGroup(configs, CONFIGS_FILE).daily_anomaly
  const loopMode = isObject(anomaly) ? anomaly['循环模式'] : undefined
  if (
    (overrides.length > 0 && overrides.length !== 2) ||
    (task === 'daily_anomaly' && loopMode !== undefined && loopMode !== '停用')
  )
    return '__custom'
  if (task) return task
  return overrides.length === 2 ? '__off' : overrides.length ? '__custom' : undefined
}

/** 材料序号列按任务类型映射到不同的原生字段。 */
export function materialFieldName(kind: JsonValue | undefined): string {
  if (kind === '异能升级材料') return '异能材料序号'
  if (kind === '空幕') return '空幕序号'
  return '弧盘材料序号'
}

export function weeklyTargets(configs: PlanConfigs): string[] {
  const weekly = fileGroup(configs, CONFIGS_FILE)[WEEKLY_ITEM]
  const raw = isObject(weekly) ? weekly['目标'] : undefined
  if (!Array.isArray(raw)) return []
  return raw.filter((item): item is string => typeof item === 'string')
}

export function weeklyState(configs: PlanConfigs): boolean | undefined {
  return routineItems(configs).find(item => item.id === WEEKLY_ITEM)?.enabled
}

/** 本日是否已显式写入异象巡礼覆写（用于区分「继承」与「显式关闭」）。 */
export function hasWeeklyOverride(configs: PlanConfigs): boolean {
  return (
    routineItems(configs).some(item => item.id === WEEKLY_ITEM) ||
    fileGroup(configs, CONFIGS_FILE)[WEEKLY_ITEM] !== undefined
  )
}

function weeklyGroup(configs: PlanConfigs): ConfigGroup {
  const weekly = fileGroup(configs, CONFIGS_FILE)[WEEKLY_ITEM]
  return isObject(weekly) ? { ...weekly } : {}
}

export function withWeeklyDefaults(configs: PlanConfigs, day: string): PlanConfigs {
  const weekly = weeklyGroup(configs)
  const startDay = WEEKDAY_START[day]
  // 轮换槽位（DayN）与 ALL 没有确定的星期，交由账号侧「每周开始运行日」决定。
  if (startDay !== undefined && weekly['每周开始运行日'] === undefined) {
    weekly['每周开始运行日'] = startDay
  }
  if (weekly['轮换起始日期'] === undefined) weekly['轮换起始日期'] = ''
  return { ...configs, [CONFIGS_FILE]: { ...fileGroup(configs, CONFIGS_FILE), [WEEKLY_ITEM]: weekly } }
}

/** 写入异象巡礼目标：`null` 回到继承，空数组表示显式关闭。 */
export function setWeekly(
  configs: PlanConfigs,
  targets: string[] | null,
  day: string
): PlanConfigs {
  const explicit = hasWeeklyOverride(configs)
  const next = cloneConfigs(configs)

  const routine = { ...fileGroup(next, ROUTINE_FILE) }
  const items = routineItems(next).filter(item => item.id !== WEEKLY_ITEM)
  if (targets !== null) items.unshift({ id: WEEKLY_ITEM, enabled: targets.length > 0 })
  if (items.length) routine['Routine Items'] = items
  else delete routine['Routine Items']
  if (Object.keys(routine).length) next[ROUTINE_FILE] = routine
  else delete next[ROUTINE_FILE]

  const configFiles = { ...fileGroup(next, CONFIGS_FILE) }
  const weekly = weeklyGroup(next)
  if (targets === null) {
    delete weekly['目标']
    delete weekly['每周开始运行日']
    delete weekly['轮换起始日期']
  } else {
    weekly['目标'] = targets
  }
  if (Object.keys(weekly).length) configFiles[WEEKLY_ITEM] = weekly
  else delete configFiles[WEEKLY_ITEM]
  if (Object.keys(configFiles).length) next[CONFIGS_FILE] = configFiles
  else delete next[CONFIGS_FILE]

  // 首次显式覆写时补齐计划专属默认值；继承状态下不写入任何键。
  return targets !== null && !explicit ? withWeeklyDefaults(next, day) : next
}

/** 写入体力任务：两项异象任务按选择归一，其余日常项保持原状。 */
export function setActivity(configs: PlanConfigs, choice: string): PlanConfigs {
  const next = cloneConfigs(configs)
  const routine = { ...fileGroup(next, ROUTINE_FILE) }
  const items = routineItems(next)
  for (const id of ANOMALY_IDS) {
    const found = items.find(item => item.id === id)
    const enabled = id === choice
    if (found) found.enabled = enabled
    else items.push({ id, enabled })
  }
  routine['Routine Items'] = items
  next[ROUTINE_FILE] = routine
  if (choice === 'daily_anomaly') {
    const configFiles = { ...fileGroup(next, CONFIGS_FILE) }
    const anomaly = fileGroup(next, CONFIGS_FILE).daily_anomaly
    configFiles.daily_anomaly = { ...(isObject(anomaly) ? anomaly : {}), '循环模式': '停用' }
    next[CONFIGS_FILE] = configFiles
  }
  return next
}

/** 写入当前生效任务的单个原生字段；没有唯一任务时原样返回。 */
export function setTaskField(
  configs: PlanConfigs,
  field: string,
  value: JsonValue
): PlanConfigs {
  const task = activityOf(configs)
  if (!task) return configs
  const next = cloneConfigs(configs)
  const configFiles = { ...fileGroup(next, CONFIGS_FILE) }
  const current = configFiles[task]
  configFiles[task] = { ...(isObject(current) ? current : {}), [field]: value }
  next[CONFIGS_FILE] = configFiles
  return next
}

export const PLAN_COLUMNS = [
  { key: '体力任务', label: 'activity', width: 120 },
  { key: '目标消耗体力', label: 'stamina', width: 104 },
  { key: '任务类型', label: 'taskType', width: 140 },
  { key: '具体奖励目标', label: 'reward', width: 116 },
  { key: '材料序号', label: 'material', width: 88 },
  { key: '追猎目标', label: 'hunt', width: 112 },
] as const

export const NUMBER_COLUMNS = new Set<string>(['目标消耗体力', '材料序号'])
export const ANOMALY_TASKS = ['daily_anomaly', 'daily_anomaly_hunter']

export function planColumnFieldName(configs: PlanConfigs, column: string): string {
  const task = anomalyTask(configs)
  return column === '材料序号' ? materialFieldName(task['任务类型']) : column
}

export function planColumnValue(configs: PlanConfigs, column: string): string | number | undefined {
  if (column === '体力任务') return staminaValue(configs)
  const task = anomalyTask(configs)
  const raw = column === '材料序号' ? task[materialFieldName(task['任务类型'])] : task[column]
  return typeof raw === 'number' || typeof raw === 'string' ? raw : undefined
}

export function isPlanColumnDisabled(configs: PlanConfigs, column: string): boolean {
  if (column === '体力任务') return false
  if (staminaValue(configs) === '__custom') return true
  const active = activityOf(configs)
  if (!active) return true
  if (column === '目标消耗体力') return false
  if (column === '追猎目标') return active !== 'daily_anomaly_hunter'
  if (active === 'daily_anomaly_hunter') return true
  const anomaly = fileGroup(configs, CONFIGS_FILE).daily_anomaly
  const kind = isObject(anomaly) ? anomaly['任务类型'] : undefined
  return column === '具体奖励目标'
    ? kind !== '经验与甲硬币'
    : column === '材料序号' && !['异能升级材料', '弧盘突破材料', '空幕'].includes(String(kind))
}
