import { Collapse } from 'antd'
import type { ReactNode } from 'react'

export function Disclosure({
  label,
  children,
  open,
  className,
}: {
  label: ReactNode
  children: ReactNode
  open?: boolean
  className?: string
}) {
  if (!label) return <div className={className}>{children}</div>
  return (
    <Collapse
      size="small"
      className={className}
      defaultActiveKey={open ? ['details'] : []}
      items={[{ key: 'details', label, children }]}
    />
  )
}
