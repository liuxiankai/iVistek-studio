import { activeStates, type Judgment } from './api'

const outcomeLabels = {
  unknown: '暂无判定',
  observed: '已记录检测结果',
  incomplete: '待确认',
  pass: '符合要求',
  fail: '不符合要求',
}

/** Presentation follows frozen results, never a plugin ID or an assumed parts list. */
export function resultSummary(
  value?: Judgment,
  options: { state?: string; historical?: boolean; error?: string } = {},
): { title: string; detail: string; tone: 'info' | 'success' | 'warning' } {
  const { state, historical, error } = options
  const ended = !!state && !activeStates.has(state)
  const valid =
    value?.version === 1 &&
    ['current', 'final', 'historical'].includes(value.scope) &&
    ['observed', 'incomplete', 'pass', 'fail'].includes(value.outcome) &&
    (value.scope !== 'final' || ['pass', 'fail'].includes(value.outcome))
  if (!valid || !value)
    return {
      title: ended ? '无有效检测结果' : historical ? '未保存有效检测结果' : '暂无有效判定',
      detail:
        error ||
        (ended
          ? '本次检测未保存有效结果，请查看结束原因。'
          : historical
            ? '此记录没有可用的检测结果。'
            : '等待有效观测；画面失效时不沿用先前判定。'),
      tone: state === 'failed' ? 'warning' : 'info',
    }
  if (value.scope === 'final')
    return {
      title: `最终判定 · ${outcomeLabels[value.outcome]}`,
      detail: '本次检测已完成；最终判定仅属于此会话。',
      tone: value.outcome === 'pass' ? 'success' : 'warning',
    }
  if (value.outcome === 'observed')
    return {
      title: ended
        ? state === 'failed'
          ? '检测异常结束'
          : '检测已结束'
        : historical || value.scope === 'historical'
          ? '历史检测结果'
          : '检测中 · 已记录检测结果',
      detail: `${error ? `${error}。` : ''}${ended ? '已保存本轮检测结果' : '记录已检测目标'}；此结果不作合格判定。`,
      tone: state === 'failed' ? 'warning' : 'info',
    }
  if (historical || value.scope === 'historical')
    return {
      title: `${ended ? (value.outcome === 'incomplete' ? '结果待确认 · ' : '未完成判定 · ') : ''}历史观测 · ${outcomeLabels[value.outcome]}`,
      detail: '这是当时保存的观测，不是最终判定，也不代表当前现场状态。',
      tone: 'info',
    }
  return {
    title: `当前判定 · ${outcomeLabels[value.outcome]}`,
    detail: '结果会随观测变化，不代表本次检测已完成。',
    tone: value.outcome === 'pass' ? 'success' : value.outcome === 'fail' ? 'warning' : 'info',
  }
}
