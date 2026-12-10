import { Alert, Button, Card, Empty, Flex, Tag, Typography } from 'antd'
import { observer } from 'mobx-react-lite'
import {
  type Definition,
  type Model,
  type Observation,
  type Result,
  operators,
  partLabel,
} from './types'
import { incomingDetector } from './workflow'

export function trialModels(definition: Definition, models: Model[]) {
  const ids = new Set(
    definition.workflow
      ? definition.workflow.nodes.flatMap((n) =>
          n.kind === 'detect' && n.model_id ? [n.model_id] : [],
        )
      : definition.rules.flatMap((rule) => rule.conditions.map((c) => c.model_id)),
  )
  return models.filter((m) => ids.has(m.id))
}
type Props = {
  definition: Definition
  models: Model[]
  seen: ReadonlyMap<string, ReadonlyMap<string, number>>
  latest?: Result
  final?: Result
  busy: boolean
  stopped: boolean
  error: string
  frames: number
  show: (index: number) => void
}
function verdictTag(passed: boolean | undefined) {
  return (
    <Tag bordered={false} color={passed == null ? 'default' : passed ? 'success' : 'error'}>
      {passed == null ? '待检测' : passed ? 'OK' : 'NG'}
    </Tag>
  )
}
function detail(o: Observation) {
  return (
    '实测 ' +
    o.actual +
    (o.unit ?? '') +
    '，要求' +
    operators[o.operator] +
    ' ' +
    o.expected +
    (o.unit ?? '')
  )
}
export default observer(function TrialResults({
  definition,
  models,
  seen,
  latest,
  final,
  busy,
  stopped,
  error,
  frames,
  show,
}: Props) {
  const result = final ?? latest
  const items = result?.items ?? []
  const graph = definition.workflow
  const referenceNodes = graph?.nodes.filter((n) => n.kind === 'reference') ?? []
  const kits = graph?.nodes.filter((n) => n.kind === 'kit') ?? []
  const byNode = new Map(items.map((i) => [i.node_id, i]))
  const referenceOnly =
    !!definition.reference_check ||
    (referenceNodes.length > 0 && !kits.length && !graph?.nodes.some((n) => n.kind === 'count'))
  const parts = kits.length
    ? kits.flatMap((n) => {
        const obs = new Map(byNode.get(n.id)?.observations.map((o) => [o.reason, o]))
        const detector = graph && incomingDetector(graph, n.id)
        const model = models.find((m) => m.id === detector?.model_id)
        return n.parts.map((p) => ({
          key: n.id + ':' + p.category,
          name: partLabel(model, p.category),
          context: kits.length > 1 ? n.name : '',
          frame: seen.get('kit:' + n.id)?.get(p.category),
          passed: obs.get(p.category)?.passed,
          count: (obs.get(p.category)?.actual ?? 0) + ' / ' + p.expected,
        }))
      })
    : definition.mode === 'continuous'
      ? models.flatMap((m) =>
          m.classes.map((name) => ({
            key: m.id + ':' + name,
            name: partLabel(m, name),
            context: models.length > 1 ? m.name : '',
            frame: seen.get(m.id)?.get(name),
            passed: frames ? (seen.get(m.id)?.has(name) ?? false) : undefined,
            count: '',
          })),
        )
      : []
  const checked = parts.filter((p) => p.passed).length
  const done = final?.state === 'finished' && typeof final.passed === 'boolean'
  const failed = error || final?.state === 'failed'
  const evidence = (frame: number) => (
    <Button size="small" type="link" disabled={busy} onClick={() => show(frame - 1)}>
      第 {frame} 帧
    </Button>
  )
  const output = graph?.nodes.find((n) => n.kind === 'output')
  const terminals = new Set(
    graph?.edges.filter((e) => e.target === output?.id).map((e) => e.source),
  )
  const checks = items.filter((i) => !i.node_id || terminals.has(i.node_id))
  let headline = '等待检测'
  let tone: 'info' | 'warning' | 'success' | 'error' = 'info'
  if (failed) {
    headline = error && frames ? '试运行中断' : '检测失败'
    tone = 'error'
  } else if (done) {
    const verdict = final.passed ? '合格' : '不合格'
    headline = referenceOnly ? verdict : '整件' + verdict + ' · ' + frames + ' 帧'
    tone = final.passed ? 'success' : 'error'
  } else if (busy) {
    headline = '检测中 · ' + frames + ' 帧'
  } else if (stopped) {
    headline = '检测已停止'
    tone = 'warning'
  }
  return (
    <Card className="trial-results" size="small" title={referenceOnly ? '贴标判定' : '检测结果'}>
      <Flex vertical gap={12} role="status" aria-label="检测判定">
        <Alert
          type={tone}
          showIcon
          title={
            <Flex align="center" gap={8}>
              {done && !failed && <strong>{final.passed ? 'OK' : 'NG'}</strong>}
              <span>{headline}</span>
            </Flex>
          }
          description={
            failed
              ? error || final?.error
              : done && !referenceOnly && checks.length
                ? final.passed
                  ? '工作流判定通过'
                  : '未通过：' +
                    checks
                      .filter((i) => !i.passed)
                      .map((i) => i.name)
                      .join('、')
                : undefined
          }
        />
        <div className="trial-checks">
          {parts.length > 0 && (
            <section aria-label="零件识别清单">
              <div className="trial-section-title">
                <Typography.Text strong>零件识别清单</Typography.Text>
                <Typography.Text type="secondary">
                  {checked} / {parts.length}
                </Typography.Text>
              </div>
              {parts.map((p) => (
                <div className="trial-row" key={p.key}>
                  <Flex vertical>
                    <Typography.Text strong>{p.name}</Typography.Text>
                    {p.count && (
                      <Typography.Text type="secondary">已检 / 要求 {p.count}</Typography.Text>
                    )}
                    {p.context && <Typography.Text type="secondary">{p.context}</Typography.Text>}
                  </Flex>
                  <Flex align="center" gap={4}>
                    {p.frame != null && evidence(p.frame)}
                    {verdictTag(p.passed)}
                  </Flex>
                </div>
              ))}
            </section>
          )}
          {(referenceNodes.length > 0 || definition.reference_check) &&
            (referenceNodes.length
              ? referenceNodes
              : [{ id: '', name: '贴标检查', ...definition.reference_check! }]
            ).map((n) => {
              const item = n.id ? byNode.get(n.id) : items[0]
              const similarity = item?.observations.find((o) => o.reason === '外观相似度')
              const offsets =
                item?.observations.filter(
                  (o) => o.reason === '水平偏移' || o.reason === '垂直偏移',
                ) ?? []
              return (
                <section aria-label={n.name} key={n.id}>
                  {referenceNodes.length > 1 && (
                    <div className="trial-section-title">
                      <Typography.Text strong>{n.name}</Typography.Text>
                    </div>
                  )}
                  <div className="trial-row">
                    <Flex vertical gap={4}>
                      <Typography.Text strong>标签存在</Typography.Text>
                      <Typography.Text type="secondary">
                        {similarity
                          ? '外观相似度 · ' + detail(similarity)
                          : '最低相似度 ' + n.min_similarity + '%'}
                      </Typography.Text>
                    </Flex>
                    {verdictTag(similarity?.passed)}
                  </div>
                  {item?.observations
                    .filter((o) => o !== similarity && !offsets.includes(o))
                    .map((o) => (
                      <div className="trial-row" key={o.reason}>
                        <Flex vertical gap={4}>
                          <Typography.Text strong>{o.reason}</Typography.Text>
                          <Typography.Text type="secondary">{detail(o)}</Typography.Text>
                        </Flex>
                        {verdictTag(o.passed)}
                      </div>
                    ))}
                  <div className="trial-row">
                    <Flex vertical gap={4}>
                      <Typography.Text strong>贴标位置</Typography.Text>
                      {offsets.length ? (
                        offsets.map((o) => (
                          <Typography.Text type="secondary" key={o.reason}>
                            {o.reason} · {detail(o)}
                          </Typography.Text>
                        ))
                      ) : (
                        <Typography.Text type="secondary">
                          {similarity && !similarity.passed
                            ? '未匹配到标签，无法计算偏移'
                            : '水平、垂直允许偏移 ' + n.max_shift + '%'}
                        </Typography.Text>
                      )}
                    </Flex>
                    {similarity && !similarity.passed && !offsets.length ? (
                      <Tag>未评估</Tag>
                    ) : (
                      verdictTag(offsets.length ? offsets.every((o) => o.passed) : undefined)
                    )}
                  </div>
                </section>
              )
            })}
          {!referenceOnly &&
            !(kits.length && [...terminals].every((id) => kits.some((n) => n.id === id))) && (
              <section aria-label="工作流判定项">
                <div className="trial-section-title">
                  <Typography.Text strong>工作流判定项</Typography.Text>
                </div>
                {checks.length
                  ? checks.map((i) => (
                      <div className="trial-row" key={i.node_id || i.name}>
                        <Flex vertical gap={4}>
                          <Typography.Text strong>{i.name}</Typography.Text>
                          {i.observations.map((o, index) => (
                            <Typography.Text type="secondary" key={index}>
                              {o.reason} · {detail(o)}
                            </Typography.Text>
                          ))}
                        </Flex>
                        <Flex vertical align="end" gap={2}>
                          {verdictTag(i.passed)}
                          {i.frame > 0 && evidence(i.frame)}
                        </Flex>
                      </div>
                    ))
                  : graph?.nodes
                      .filter((n) => terminals.has(n.id))
                      .map((n) => (
                        <div key={n.id} className="trial-row">
                          <Typography.Text>{n.name}</Typography.Text>
                          {verdictTag(undefined)}
                        </div>
                      ))}
                {!checks.length && !terminals.size && (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="等待检测结果" />
                )}
              </section>
            )}
        </div>
      </Flex>
    </Card>
  )
})
