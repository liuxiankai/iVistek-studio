import { Disclosure } from '../../components/Disclosure'
import { Badge, Card, Flex, Slider, Typography } from 'antd'

import { Fragment } from 'react'
import { derive, entries, observe, state, view } from '../../lib/viewModel'
import { terminal, type TrainingTask } from './api'
type Props = { task: TrainingTask } & {}
export default view<Props>((props) => {
  const history = derive(() => props.task.evidence?.history ?? [])
  const cursor = state(0)
  observe(
    [() => props.task.id, () => history.value.length] as const,
    ([id, count], previous) => {
      const last = Math.max(0, count - 1)
      cursor.value =
        !previous || id !== previous[0] || cursor.value >= previous[1] - 1
          ? last
          : Math.min(cursor.value, last)
    },
    { immediate: true },
  )
  const selected = derive(() => history.value[cursor.value])
  const best = derive(() => props.task.evidence?.best_epoch)
  const complete = derive(
    () =>
      history.value.length === props.task.epoch &&
      history.value.every((item, i) => item.epoch === i + 1),
  )
  const groups = [
    {
      title: '验证表现',
      ratio: true,
      series: [
        { key: 'metrics/mAP50(B)', label: 'mAP50', color: '#2563eb' },
        { key: 'metrics/mAP50-95(B)', label: 'mAP50–95', color: '#7c3aed' },
        { key: 'metrics/precision(B)', label: '精确率', color: '#0891b2' },
        { key: 'metrics/recall(B)', label: '召回率', color: '#d97706' },
      ],
    },
    {
      title: '训练与验证损失',
      ratio: false,
      series: [
        { key: 'train/box_loss', label: '训练框损失', color: '#2563eb' },
        { key: 'val/box_loss', label: '验证框损失', color: '#7c3aed' },
        { key: 'train/cls_loss', label: '训练类别损失', color: '#0891b2' },
        { key: 'val/cls_loss', label: '验证类别损失', color: '#d97706' },
      ],
    },
  ]
  const charts = derive(() =>
    groups.map((group) => {
      const values = history.value.flatMap((row) =>
        group.series.map((s) => row.metrics[s.key]).filter((v): v is number => v !== undefined),
      )
      const max = group.ratio ? 1 : Math.max(0.01, ...values)
      return {
        ...group,
        max,
        lines: group.series.map((series) => {
          let previous = -1
          const path = history.value
            .map((row) => {
              const value = row.metrics[series.key]
              if (value === undefined) {
                previous = -1
                return ''
              }
              const command = previous === row.epoch - 1 ? 'L' : 'M'
              previous = row.epoch
              return `${command}${x(row.epoch)},${200 - (value / max) * 175}`
            })
            .join(' ')
          return { ...series, path }
        }),
      }
    }),
  )
  function x(epoch: number) {
    return 45 + ((epoch - 1) / Math.max(1, props.task.epoch - 1)) * 465
  }
  function value(number: number | undefined, ratio = false) {
    return number === undefined
      ? '未记录'
      : ratio
        ? `${(number * 100).toFixed(2)}%`
        : number.toFixed(4)
  }
  const runtimeLabels: Record<string, string> = {
    ultralytics: 'Ultralytics',
    torch: 'PyTorch',
    cuda: 'CUDA',
    device: '实际设备',
    device_name: '设备名称',
    amp: '实际混合精度',
    workers: '实际加载进程',
    batch: '实际批大小',
    image_size: '输入尺寸',
    seed: '随机种子',
    cache_requested: '请求图片缓存',
    initial_sha256: '初始权重指纹',
    validation_revision: '训练验证口径',
    nms_iou: 'NMS IoU',
    max_det: '预测数量上限',
    patience: '早停等待轮数（0 为关闭）',
  }
  const bindings = { history, best, complete, charts, selected, cursor }
  return () => {
    const history = bindings.history.value
    const best = bindings.best.value
    const complete = bindings.complete.value
    const charts = bindings.charts.value
    const selected = bindings.selected.value
    const cursor = bindings.cursor.value
    const { task } = props
    return (
      <>
        <Flex vertical gap={12} component="section" aria-label="训练历史">
          <Flex component="header" align="center" gap={12}>
            <div>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {'训练过程'}
              </Typography.Title>
            </div>
            {history.length ? (
              <span>
                {'已记录 '}
                {history.length}
                {' 轮'}
              </span>
            ) : null}
          </Flex>
          {!history.length ? (
            <div>
              <strong>
                {task.epoch || terminal.has(task.state)
                  ? '此任务没有记录逐轮历史'
                  : '第一轮完成后显示训练曲线'}
              </strong>
            </div>
          ) : (
            <>
              <Flex wrap gap="middle" className="md-subtle">
                <span>
                  {'最佳权重轮次 '}
                  <strong>{best ? `第 ${best} 轮` : '未记录'}</strong>
                </span>
                <span>
                  {'已记录训练用时 '}
                  <strong>
                    {((history.at(-1)?.elapsed_seconds ?? 0) / 60).toFixed(1)}
                    {' 分钟'}
                  </strong>
                </span>
                <span>
                  {'记录完整性 '}
                  <strong>{complete ? '连续完整' : '部分轮次缺失'}</strong>
                </span>
              </Flex>
              <Flex wrap gap={16} className="md-pair">
                {(charts ?? []).map((chart) => (
                  <Card key={chart.title} title={chart.title} size="small">
                    <svg
                      style={{
                        display: 'block',
                        width: '100%',
                        maxHeight: 240,
                        fill: 'var(--ant-color-text-secondary)',
                      }}
                      viewBox="0 0 540 230"
                      role="img"
                      aria-label={chart.title + '曲线'}
                    >
                      <title>
                        {chart.title}
                        {'，共 '}
                        {history.length}
                        {' 轮。可用下方轮次选择查看数值。'}
                      </title>
                      {[0, 0.5, 1].map((tick) => (
                        <g key={tick}>
                          <line
                            x1="45"
                            x2="510"
                            y1={200 - tick * 175}
                            y2={200 - tick * 175}
                            stroke="var(--ant-color-border)"
                          />
                          <text x="36" y={204 - tick * 175} textAnchor="end">
                            {(tick * chart.max * (chart.ratio ? 100 : 1)).toFixed(
                              chart.ratio ? 0 : 2,
                            )}
                            {chart.ratio ? '%' : ''}
                          </text>
                        </g>
                      ))}
                      {best ? (
                        <line
                          x1={x(best)}
                          x2={x(best)}
                          y1="25"
                          y2="200"
                          stroke="var(--ant-color-text-secondary)"
                          strokeDasharray="4 4"
                        />
                      ) : null}
                      {(chart.lines ?? []).map((line) => (
                        <path
                          key={line.key}
                          d={line.path}
                          stroke={line.color}
                          fill="none"
                          strokeWidth="2"
                        />
                      ))}
                      {selected ? (
                        <>
                          <line
                            x1={x(selected.epoch)}
                            x2={x(selected.epoch)}
                            y1="25"
                            y2="200"
                            stroke="var(--ant-color-border)"
                          />
                          {(chart.lines ?? []).map((line) => (
                            <Fragment key={line.key}>
                              {selected.metrics[line.key] !== undefined ? (
                                <circle
                                  cx={x(selected.epoch)}
                                  cy={200 - (selected.metrics[line.key]! / chart.max) * 175}
                                  r="3.5"
                                  fill={line.color}
                                />
                              ) : null}
                            </Fragment>
                          ))}
                        </>
                      ) : null}
                      <text x="45" y="221">
                        {'第 1 轮'}
                      </text>
                      <text x="510" y="221" textAnchor="end">
                        {'第 '}
                        {task.epoch}
                        {' 轮'}
                      </text>
                    </svg>
                    <Flex wrap gap="small">
                      {(chart.lines ?? []).map((line) => (
                        <Flex key={line.key} align="center" gap={5}>
                          <Badge color={line.color} />
                          {line.label}
                          <b>{value(selected?.metrics[line.key], chart.ratio)}</b>
                        </Flex>
                      ))}
                    </Flex>
                  </Card>
                ))}
              </Flex>
              {history.length > 1 && (
                <div>
                  <span>查看训练轮次 · 第 {selected?.epoch} 轮</span>
                  <Slider
                    min={0}
                    max={history.length - 1}
                    step={1}
                    value={cursor}
                    ariaValueTextFormatterForHandle={(n) => `第 ${history[n]?.epoch ?? ''} 轮`}
                    ariaLabelForHandle="查看训练轮次"
                    onChange={(n) => {
                      if (typeof n === 'number') bindings.cursor.value = n
                    }}
                  />
                </div>
              )}
              {selected ? (
                <Disclosure
                  label={
                    <>
                      {'第 '}
                      {selected.epoch}
                      {' 轮全部指标与学习率'}
                    </>
                  }
                >
                  <dl>
                    {entries(selected.metrics ?? {}).map(([key, number]) => (
                      <Fragment key={key}>
                        <dt>{key}</dt>
                        <dd>{value(number)}</dd>
                      </Fragment>
                    ))}
                  </dl>
                </Disclosure>
              ) : null}
            </>
          )}
          <Disclosure label={<> {'实际运行配置与版本'} </>}>
            {!Object.keys(task.evidence?.runtime ?? {}).length ? (
              <p>{' 此任务尚未记录运行环境，不能据此确认与其他训练的执行条件相同。 '}</p>
            ) : (
              <dl>
                {entries(task.evidence?.runtime ?? {}).map(([key, text]) => (
                  <Fragment key={key}>
                    <dt>{runtimeLabels[key] ?? key}</dt>
                    <dd>{text || '未记录'}</dd>
                  </Fragment>
                ))}
              </dl>
            )}
          </Disclosure>
        </Flex>
      </>
    )
  }
})
