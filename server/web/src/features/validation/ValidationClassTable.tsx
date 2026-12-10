import type { TableColumnsType } from 'antd'
import { Card, Table, Flex, Space, Typography, Button } from 'antd'
import { derive, state, view } from '../../lib/viewModel'
import { categoryLabel } from '../projects/api'
import { percent, type ValidationRun } from './api'
type Issue = 'false_positive' | 'false_negative'
type Props = { run: ValidationRun; category: string | null; kind: string } & {
  onInspect?: (...args: [category: string | null, kind: Issue]) => void
}
export default view<Props>((props) => {
  const rates = state(false)
  const rows = derive(() => [
    { id: null, name: '全部类别', description: '', ...props.run.report },
    ...[...props.run.report.categories].sort((a, b) => b.fp + b.fn - (a.fp + a.fn)),
  ])
  const issues = [
    { key: 'fp', kind: 'false_positive', name: '误检' },
    { key: 'fn', kind: 'false_negative', name: '漏检' },
  ] as const
  const bindings = { rates, rows }
  return () => {
    const rates = bindings.rates.value
    const rows = bindings.rows.value

    const { category, kind } = props
    type ResultRow = (typeof rows)[number]
    const columns: TableColumnsType<ResultRow> = [
      {
        key: 'category',
        title: '类别',
        rowScope: 'row',
        render: (_, row) => (
          <Flex vertical title={categoryLabel(row)}>
            <Typography.Text strong>{row.description || row.name}</Typography.Text>
            {row.description && <Typography.Text type="secondary">{row.name}</Typography.Text>}
          </Flex>
        ),
      },
    ]
    if (rates) {
      columns.push(
        {
          key: 'precision',
          title: '精确率',
          align: 'right',
          render: (_, row) => percent(row.precision),
        },
        { key: 'recall', title: '召回率', align: 'right', render: (_, row) => percent(row.recall) },
      )
    } else {
      columns.push({ key: 'tp', title: '正确', dataIndex: 'tp', align: 'right' })
      for (const issue of issues) {
        columns.push({
          key: issue.key,
          title: issue.name,
          align: 'right',
          render: (_, row) => {
            const active = row.id === category && kind === issue.kind
            return row[issue.key] ? (
              <Button
                size="small"
                type={active ? 'primary' : 'link'}
                aria-pressed={active}
                aria-label={`查看${row.description || row.name}的${issue.name}图片`}
                onClick={() => props.onInspect?.(row.id, issue.kind)}
              >
                {row[issue.key]}
              </Button>
            ) : (
              0
            )
          },
        })
      }
    }
    return (
      <>
        <Card className="report-classes" styles={{ body: { flex: 1, display: 'flex' } }}>
          <Flex
            vertical
            gap={12}
            component="section"
            aria-label="各类别表现"
            style={{ flex: 1, minWidth: 0 }}
          >
            <Flex component="header" align="center" wrap justify="space-between" gap={8}>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {'各类别表现'}
              </Typography.Title>
              <Space.Compact role="group" aria-label="类别统计视图">
                <Button
                  htmlType="button"
                  size="small"
                  color={!rates ? 'primary' : 'default'}
                  variant={!rates ? 'filled' : 'outlined'}
                  aria-pressed={!rates}
                  onClick={() => {
                    bindings.rates.value = false
                  }}
                >
                  {'目标数'}
                </Button>
                <Button
                  htmlType="button"
                  size="small"
                  color={rates ? 'primary' : 'default'}
                  variant={rates ? 'filled' : 'outlined'}
                  aria-pressed={rates}
                  onClick={() => {
                    bindings.rates.value = true
                  }}
                >
                  {'指标'}
                </Button>
              </Space.Compact>
            </Flex>
            <div
              className="report-class-scroll"
              role="region"
              aria-label="类别统计明细"
              tabIndex={0}
            >
              <Table<ResultRow>
                size="small"
                pagination={false}
                columns={columns}
                dataSource={rows}
                rowKey={(row) => row.id ?? 'all'}
              />
            </div>
          </Flex>
        </Card>
      </>
    )
  }
})
