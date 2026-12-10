import { Button, Flex, Typography } from 'antd'
import type { ReactNode } from 'react'
export function RecordChoice({
  name,
  meta,
  selected,
  label,
  onClick,
}: {
  name: string
  meta: ReactNode
  selected: boolean
  label?: string
  onClick: () => void
}) {
  return (
    <Button
      block
      color={selected ? 'primary' : 'default'}
      variant={selected ? 'filled' : 'text'}
      aria-label={label}
      aria-current={selected ? 'true' : undefined}
      aria-pressed={selected}
      onClick={onClick}
      style={{
        height: 'auto',
        textAlign: 'start',
        justifyContent: 'start',
        padding: '10px 12px',
        minWidth: 0,
      }}
    >
      <Flex vertical gap={4} style={{ width: '100%', minWidth: 0 }}>
        <Typography.Text strong ellipsis title={name}>
          {name}
        </Typography.Text>
        <Flex
          wrap
          align="center"
          gap={8}
          style={{ fontSize: 12, color: 'var(--ant-color-text-secondary)', whiteSpace: 'normal' }}
        >
          {meta}
        </Flex>
      </Flex>
    </Button>
  )
}
