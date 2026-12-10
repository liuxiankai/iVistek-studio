import { Button, Flex, Statistic, Tag, Typography } from 'antd'

import MeasuredProgress from '../../components/MeasuredProgress'
import { ArrowUpRight } from 'lucide-react'
import { finished, percent, validationStates, type ValidationRun } from './api'

export function ValidationStatus({ run }: { run: ValidationRun }) {
  const cancelling = run.cancel_requested && !finished.has(run.state)
  const color = cancelling
    ? 'warning'
    : run.state === 'succeeded'
      ? 'success'
      : run.state === 'failed'
        ? 'error'
        : run.state === 'running'
          ? 'primary'
          : 'default'
  return (
    <Tag color={color === 'primary' ? 'processing' : color}>
      {cancelling ? '正在取消' : (validationStates[run.state] ?? run.state)}
    </Tag>
  )
}

type Props = {
  run: ValidationRun
  kind: string
  category: string | null
  onInspect: (value: null, kind: string) => void
}
export default function ValidationSummary({ run, kind, category, onInspect }: Props) {
  const { report, completed, total } = run
  const active = !finished.has(run.state)
  const measurable = run.state === 'running' && total > 0
  const coverage = `已验证 ${completed.toLocaleString()} / ${total.toLocaleString()} 张`
  const heading =
    run.state === 'succeeded'
      ? '验证结果'
      : completed
        ? '阶段结果'
        : active
          ? '验证进度'
          : '无已验证图片'
  return (
    <Flex
      component="section"
      vertical
      gap={12}
      aria-label="验证结果概览"
      className="report-summary"
    >
      <Flex align="baseline" wrap gap="small">
        <Typography.Text strong>{heading}</Typography.Text>
        {!active && <Typography.Text type="secondary">{coverage}</Typography.Text>}
        {completed > 0 && (
          <Typography.Text type="secondary">
            置信度 {run.options.confidence} · 匹配 IoU {run.options.match_iou}
          </Typography.Text>
        )}
      </Flex>
      {active && (
        <MeasuredProgress
          label="验证图片进度"
          caption={coverage}
          total={measurable ? total : undefined}
          value={measurable ? completed : undefined}
        />
      )}
      {completed > 0 && (
        <>
          <div className="report-statistics">
            <Statistic className="report-f1" title="F1" value={percent(report.f1)} />
            <Statistic title="精确率" value={percent(report.precision)} />
            <Statistic title="召回率" value={percent(report.recall)} />
            <Statistic title="正确目标" value={report.tp} />
            {(
              [
                ['false_positive', '误检', report.fp],
                ['false_negative', '漏检', report.fn],
              ] as const
            ).map(([filter, label, count]) => (
              <Flex vertical align="start" key={filter}>
                <Typography.Text type="secondary">{label}目标</Typography.Text>
                <Button
                  type="link"
                  className="report-issue-count"
                  disabled={!count}
                  aria-label={`筛选全部类别的${label}图片`}
                  aria-pressed={!category && kind === filter}
                  onClick={() => onInspect(null, filter)}
                >
                  {count.toLocaleString()}
                  {count > 0 && <ArrowUpRight size={15} />}
                </Button>
              </Flex>
            ))}
          </div>
          {run.state !== 'succeeded' && (
            <Typography.Text type="secondary">指标仅统计已验证图片。</Typography.Text>
          )}
        </>
      )}
    </Flex>
  )
}
