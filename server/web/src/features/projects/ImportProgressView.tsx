import { ProgressTrack } from '../../components/ProgressTrack'

import { Flex, Spin, Steps, Typography } from 'antd'
import { view } from '../../lib/viewModel'

type Props = {
  title: string
  detail: string
  percentage: number | null
  steps: string[]
  step: number
} & {}
export default view<Props>((props) => {
  return () => {
    const { steps, step, title, percentage, detail } = props
    return (
      <Flex vertical gap="small" role="status" aria-live="polite">
        <Steps
          size="small"
          current={step}
          aria-hidden="true"
          items={(steps ?? []).map((label) => ({ title: label }))}
        />
        {/* antd Steps 不输出 aria-current，步骤语义交给这个仅供读屏的有序列表 */}
        <ol
          aria-label="导入阶段"
          style={{
            position: 'absolute',
            width: 1,
            height: 1,
            margin: 0,
            padding: 0,
            overflow: 'hidden',
            clip: 'rect(0 0 0 0)',
            whiteSpace: 'nowrap',
          }}
        >
          {(steps ?? []).map((label, index) => (
            <li key={label} aria-current={index === step ? 'step' : undefined}>
              {label}
            </li>
          ))}
        </ol>
        <Flex align="center" justify="space-between" gap="small">
          <Typography.Text strong>{title}</Typography.Text>
          <Flex align="center" gap={6}>
            {percentage === null ? <Spin size="small" /> : null}
            <Typography.Text type="secondary">
              {percentage === null ? '处理中' : `${percentage}%`}
            </Typography.Text>
          </Flex>
        </Flex>
        {percentage === null ? null : (
          <ProgressTrack aria-label={title} variant="determinate" value={percentage} />
        )}
        <Typography.Text type="secondary">{detail}</Typography.Text>
      </Flex>
    )
  }
})
