import { Col, Row } from 'antd'
import { Children, isValidElement, type ReactNode } from 'react'
type Props = { children: ReactNode; className?: string; columns?: number; sidebar?: boolean }
export function BusinessGrid({ children, className, columns = 2, sidebar }: Props) {
  const items = Children.toArray(children)
  return (
    <Row gutter={[16, 16]} className={className} align="top">
      {items.map((child, i) => (
        <Col
          key={isValidElement(child) && child.key != null ? child.key : i}
          xs={24}
          lg={sidebar && items.length > 1 ? (i === 0 ? 8 : 16) : 24 / Math.min(columns, 2)}
          xl={sidebar && items.length > 1 ? (i === 0 ? 6 : 18) : 24 / columns}
          style={{ minWidth: 0 }}
        >
          {child}
        </Col>
      ))}
    </Row>
  )
}
