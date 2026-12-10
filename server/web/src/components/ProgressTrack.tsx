import { Progress, Spin } from 'antd'
import type { AriaAttributes } from 'react'

type Props = AriaAttributes & {
  variant?: 'indeterminate' | 'determinate'
  value?: number
  color?: string
}
export function ProgressTrack({ variant, value, color, ...aria }: Props) {
  const pending = variant === 'indeterminate'
  return (
    <div
      role="progressbar"
      aria-valuemin={pending ? undefined : 0}
      aria-valuemax={pending ? undefined : 100}
      aria-valuenow={pending ? undefined : value}
      {...aria}
    >
      <div aria-hidden="true">
        {pending ? (
          <Spin size="small" />
        ) : (
          <Progress
            percent={value}
            showInfo={false}
            size="small"
            status={color === 'error' ? 'exception' : color === 'success' ? 'success' : 'normal'}
          />
        )}
      </div>
    </div>
  )
}
