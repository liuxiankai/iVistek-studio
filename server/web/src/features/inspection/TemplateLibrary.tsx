import {
  Badge,
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Input,
  Row,
  Table,
  Tag,
  Typography,
  theme,
} from 'antd'
import { ArrowRight, Boxes, Layers, Monitor, ScanLine, Search } from 'lucide-react'
import { useState } from 'react'
import { modes, presets, type Template } from './types'

type Props = {
  templates: Template[]
  onPreset?: (key: string) => void
  onEdit?: (template: Template) => void
  onApply?: (template: Template) => void
}
const updated = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  hour12: false,
})
export default function TemplateLibrary({ templates, onPreset, onEdit, onApply }: Props) {
  const [query, setQuery] = useState('')
  const { token } = theme.useToken()
  const styles = {
    assembly: { icon: Layers, color: token.colorPrimary, bg: token.colorPrimaryBg },
    label: { icon: ScanLine, color: token.colorSuccess, bg: token.colorSuccessBg },
    count: { icon: Boxes, color: token.purple, bg: token.purple1 },
  }
  const rows = templates.filter((t) =>
    t.definition.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  )
  return (
    <>
      <section aria-label="内置模板">
        <Typography.Title level={5} style={{ margin: '0 0 12px' }}>
          内置模板
        </Typography.Title>
        <Row gutter={[16, 16]}>
          {presets.map((p) => {
            const { icon: Icon, color, bg } = styles[p.key]
            return (
              <Col key={p.key} xs={24} lg={8} style={{ display: 'flex' }}>
                <Card className="inspection-preset">
                  <Flex align="center" gap={12}>
                    <span className="inspection-glyph" style={{ color, background: bg }}>
                      <Icon size={21} />
                    </span>
                    <Typography.Title level={5} style={{ margin: 0 }}>
                      {p.name}
                    </Typography.Title>
                  </Flex>
                  <Typography.Paragraph type="secondary">{p.detail}</Typography.Paragraph>
                  <Flex wrap align="center" justify="space-between" gap={8}>
                    <Tag>{modes[p.mode]}</Tag>
                    <Button
                      type="link"
                      data-preset={p.key}
                      aria-label={'使用' + p.name + '模板'}
                      onClick={() => onPreset?.(p.key)}
                    >
                      使用模板 <ArrowRight size={14} />
                    </Button>
                  </Flex>
                </Card>
              </Col>
            )
          })}
        </Row>
      </section>
      <Card
        title={
          <Flex align="center" gap={8}>
            工作空间模板 <Badge count={templates.length} showZero color={token.colorTextTertiary} />
          </Flex>
        }
        extra={
          templates.length > 0 && (
            <Input
              allowClear
              prefix={<Search size={15} />}
              aria-label="搜索模板"
              placeholder="搜索模板名称"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ width: 195 }}
            />
          )
        }
      >
        {templates.length ? (
          <Table<Template>
            size="middle"
            rowKey="id"
            dataSource={rows}
            pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
            scroll={{ x: 620 }}
            locale={{ emptyText: '没有符合条件的模板' }}
            columns={[
              {
                title: '模板名称',
                key: 'name',
                ellipsis: true,
                render: (_, t) => (
                  <Button type="link" className="inspection-name" onClick={() => onEdit?.(t)}>
                    {t.definition.name}
                  </Button>
                ),
              },
              { title: '检测方式', width: 112, render: (_, t) => modes[t.definition.mode] },
              {
                title: '节点',
                width: 66,
                render: (_, t) => t.definition.workflow?.nodes.length ?? '—',
              },
              { title: '版本', width: 74, render: (_, t) => <Tag>v{t.revision}</Tag> },
              {
                title: '更新时间',
                width: 160,
                render: (_, t) => updated.format(new Date(t.updated_at)),
              },
              {
                title: '操作',
                width: 106,
                render: (_, t) => (
                  <Button
                    type="link"
                    size="small"
                    icon={<Monitor size={14} />}
                    onClick={() => onApply?.(t)}
                  >
                    用于设备
                  </Button>
                ),
              },
            ]}
          />
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="尚未保存模板，可新建空白模板或使用上方的内置模板"
          />
        )}
      </Card>
    </>
  )
}
