import { Badge, Button, Card, Flex, Statistic, Table, Tag, Typography, theme } from 'antd'
import { useState, type ReactNode } from 'react'
import type { ColumnsType } from 'antd/es/table'
import { CircleAlert, CircleCheck, CircleX } from 'lucide-react'
import { Disclosure } from '../../components/Disclosure'
import { BusinessGrid } from '../../components/BusinessGrid'
import { type DatasetReport, splitLabels } from './api'

type Finding = { title: string; detail?: string; categories?: string[] }

function warningMessages(warnings: string[]): Finding[] {
  const train: string[] = [],
    val: string[] = [],
    other: Finding[] = []
  for (const warning of warnings) {
    const training = /^类别 (.+) 在训练集中没有目标。$/.exec(warning)
    const validation = /^类别 (.+) 在验证集中没有目标，无法充分评估该类别。$/.exec(warning)
    if (training?.[1]) train.push(training[1])
    else if (validation?.[1]) val.push(validation[1])
    else {
      const split = /^(.+?)[；，](.+)$/.exec(warning)
      other.push(split ? { title: split[1]!, detail: split[2]! } : { title: warning })
    }
  }
  return [
    ...(train.length
      ? [{ title: `训练集缺少 ${train.length} 个类别的标注目标`, categories: train }]
      : []),
    ...(val.length
      ? [{ title: `验证集缺少 ${val.length} 个类别的标注目标，难以评估这些类别`, categories: val }]
      : []),
    ...other,
  ]
}

function AffectedCategories({ names }: { names: string[] }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <Flex wrap gap={4} align="center">
      {(expanded ? names : names.slice(0, 4)).map((name, i) => (
        <Tag
          key={i}
          bordered={false}
          style={{ margin: 0, maxWidth: '100%', whiteSpace: 'normal', overflowWrap: 'anywhere' }}
        >
          {name}
        </Tag>
      ))}
      {names.length > 4 && (
        <Button
          size="small"
          type="link"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? '收起类别' : '另 ' + (names.length - 4) + ' 个类别'}
        </Button>
      )}
    </Flex>
  )
}

function FindingRows({ items }: { items: Finding[] }) {
  return (
    <Flex component="ul" vertical style={{ margin: 0, padding: 0, listStyle: 'none' }}>
      {items.map(({ title, detail, categories }, i) => (
        <Flex
          component="li"
          key={i}
          vertical
          gap={4}
          style={{
            paddingBlock: 10,
            overflowWrap: 'anywhere',
            borderTop: '1px solid var(--ant-color-split)',
          }}
        >
          <Typography.Text strong>{title}</Typography.Text>
          {detail && <Typography.Text type="secondary">{detail}</Typography.Text>}
          {categories && <AffectedCategories names={categories} />}
        </Flex>
      ))}
    </Flex>
  )
}

function DatasetChecks({
  report,
  saved,
  confirmation,
}: {
  report: DatasetReport
  saved?: boolean
  confirmation?: ReactNode
}) {
  const { token } = theme.useToken()
  const errors = report.errors.length
  const warnings = report.warnings.length
  const Icon = errors ? CircleX : warnings ? CircleAlert : CircleCheck
  return (
    <Card size="small" styles={{ body: { padding: '12px 16px' } }}>
      <Flex component="section" vertical gap={8} aria-label="数据检查">
        <Flex align="center" justify="space-between" gap={8} wrap>
          <Flex align="center" gap={8}>
            <Icon
              size={18}
              color={errors ? token.colorError : warnings ? token.colorWarning : token.colorSuccess}
              aria-hidden
            />
            <Typography.Title level={5} style={{ margin: 0 }}>
              数据检查
            </Typography.Title>
          </Flex>
          <Flex wrap gap={12}>
            {errors > 0 && <Badge status="error" text={errors + ' 项错误'} />}
            {warnings > 0 && <Badge status="warning" text={warnings + ' 条提醒'} />}
            {!errors && !warnings && <Typography.Text type="success">检查通过</Typography.Text>}
          </Flex>
        </Flex>
        {errors > 0 && (
          <div role="alert">
            <Typography.Text type="danger" strong>
              {saved ? '检查未通过' : '需处理后才能创建'}
            </Typography.Text>
            <FindingRows items={report.errors.map((title) => ({ title }))} />
          </div>
        )}
        {warnings > 0 && (
          <div>
            {errors > 0 && <Typography.Text type="secondary">其他提醒</Typography.Text>}
            <FindingRows items={warningMessages(report.warnings)} />
          </div>
        )}
        {confirmation && (
          <div style={{ borderTop: '1px solid ' + token.colorSplit, paddingTop: 12 }}>
            {confirmation}
          </div>
        )}
      </Flex>
    </Card>
  )
}

type CategoryRow = DatasetReport['categories'][number]

const categoryColumns: ColumnsType<CategoryRow> = [
  { title: '训练序号', dataIndex: 'class_index', key: 'class_index', width: 96 },
  { title: '类别标识', dataIndex: 'name', key: 'name' },
  {
    title: '中文说明',
    dataIndex: 'description',
    key: 'description',
    render: (description: string) =>
      description ? description : <Typography.Text type="secondary">未填写</Typography.Text>,
  },
  { title: '训练目标', dataIndex: 'train', key: 'train', align: 'right' },
  { title: '验证目标', dataIndex: 'val', key: 'val', align: 'right' },
  { title: '测试目标', dataIndex: 'test', key: 'test', align: 'right' },
]

export function CategoryDistribution({ categories }: { categories: CategoryRow[] }) {
  return (
    <Table<CategoryRow>
      rowKey="id"
      size="small"
      columns={categoryColumns}
      dataSource={categories}
      pagination={false}
      scroll={{ x: 'max-content' }}
    />
  )
}

type Props = {
  report: DatasetReport
  iteration?: boolean
  saved?: boolean
  confirmation?: ReactNode
}
export default function DatasetReportView({ report, iteration, saved, confirmation }: Props) {
  return (
    <Flex vertical gap={20}>
      <DatasetChecks report={report} saved={saved} confirmation={confirmation} />
      <Flex component="section" vertical gap={12} aria-label="数据概览">
        <Typography.Title level={5} style={{ marginBlock: 0 }}>
          数据概览
        </Typography.Title>
        <BusinessGrid columns={4}>
          {(Object.keys(splitLabels) as (keyof typeof splitLabels)[]).map((split) => (
            <Statistic
              key={split}
              title={splitLabels[split]}
              value={report.splits[split]}
              suffix="张"
            />
          ))}
          <div>
            <Statistic title="标注目标" value={report.objects} />
            <Typography.Text type="secondary">无目标图片 {report.empty_images} 张</Typography.Text>
          </div>
        </BusinessGrid>
        {iteration && (
          <Disclosure label={<>与来源版本的差异</>}>
            <p>
              保留 {report.changes.retained} 张图片，新增 {report.changes.added} 张，
              {report.changes.changed} 张的标注或图片信息有变化。
            </p>
            <p>
              新增 {report.changes.categories_added} 个类别，修改{' '}
              {report.changes.categories_changed} 个类别。
            </p>
          </Disclosure>
        )}
      </Flex>
      {!saved && (
        <Disclosure
          label={
            <>
              类别分布 · <span>{report.categories.length} 个类别</span>
            </>
          }
        >
          <CategoryDistribution categories={report.categories} />
        </Disclosure>
      )}
    </Flex>
  )
}
