import { Flex, Typography } from 'antd'
import { ProgressTrack } from './ProgressTrack'

export default function MeasuredProgress({
  label,
  caption,
  value,
  total,
}: {
  label: string
  caption: string
  value?: number
  total?: number
}) {
  const percent =
    value != null && total != null && total > 0
      ? Math.max(0, Math.min(100, (value * 100) / total))
      : null
  return (
    <Flex vertical gap={6}>
      <Flex align="baseline" justify="space-between" gap="small">
        {caption}
        {percent !== null && <Typography.Text strong>{Math.round(percent)}%</Typography.Text>}
      </Flex>
      <ProgressTrack
        aria-label={label}
        variant={percent === null ? 'indeterminate' : 'determinate'}
        value={percent ?? undefined}
        aria-valuemin={percent === null ? undefined : 0}
        aria-valuenow={percent === null ? undefined : value}
        aria-valuemax={percent === null ? undefined : total}
        aria-valuetext={caption}
      />
    </Flex>
  )
}
