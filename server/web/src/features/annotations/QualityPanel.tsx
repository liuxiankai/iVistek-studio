import { BusinessGrid } from '../../components/BusinessGrid'
import { Alert, Button, Card, Flex, Skeleton, Statistic, Table, Typography } from 'antd'
import { RefreshCw } from 'lucide-react'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { afterMount, derive, entries, state, view } from '../../lib/viewModel'
import { projectPath } from '../projects/api'
import { type Quality, stateLabels } from './api'
type Props = { projectId: string } & {}
export default view<Props>((props) => {
  const data = state<Quality>(),
    error = state(''),
    busy = state(false)
  async function load() {
    busy.value = true
    error.value = ''
    try {
      data.value = await request<Quality>(`${projectPath(props.projectId)}/quality`)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(load)
  const categories = derive(() =>
    [...(data.value?.categories ?? [])].sort(
      (a, b) => b.objects - a.objects || a.name.localeCompare(b.name),
    ),
  )
  const maxObjects = derive(() => categories.value[0]?.objects || 1)
  const bindings = { busy, error, data, categories, maxObjects }
  return () => {
    const busy = bindings.busy.value
    const error = bindings.error.value
    const data = bindings.data.value

    const categories = bindings.categories.value
    const maxObjects = bindings.maxObjects.value
    const { projectId } = props
    return (
      <Flex vertical gap="middle">
        <Flex align="center" justify="space-between" wrap gap="middle">
          <Typography.Text type="secondary">选择标注状态，进入工作台查看对应图片。</Typography.Text>
          <Button icon={<RefreshCw size={14} />} loading={busy} onClick={load}>
            刷新检查
          </Button>
        </Flex>
        {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
        {!data && busy ? (
          <BusinessGrid columns={3}>
            {[0, 1, 2].map((index) => (
              <Card key={index} size="small">
                <Skeleton active title={{ width: '50%' }} paragraph={{ rows: 1 }} />
              </Card>
            ))}
          </BusinessGrid>
        ) : data ? (
          <>
            <BusinessGrid columns={3}>
              {entries(stateLabels ?? {}).map(([key, label]) => (
                <RouteLink
                  key={key}
                  style={{ display: 'block', height: '100%' }}
                  to={{ path: `/projects/${projectId}/annotate`, query: { state: key } }}
                >
                  <Card size="small" hoverable style={{ height: '100%' }}>
                    <Statistic title={label} value={data.states[key] ?? 0} />
                    <Typography.Text type="secondary">查看图片</Typography.Text>
                  </Card>
                </RouteLink>
              ))}
            </BusinessGrid>
            <Alert
              type={data.tiny_images ? 'warning' : 'success'}
              showIcon
              message={
                data.tiny_images
                  ? `${data.tiny_images} 张图片包含宽或高小于 3 像素的目标框，请确认是否误操作。`
                  : '未发现宽或高小于 3 像素的目标框。'
              }
              action={
                data.tiny_images ? (
                  <RouteLink
                    to={{ path: `/projects/${projectId}/annotate`, query: { quality: 'tiny' } }}
                  >
                    查看问题图片
                  </RouteLink>
                ) : undefined
              }
            />
            {data.categories.length ? (
              <>
                <Table
                  size="small"
                  rowKey="id"
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                  dataSource={categories}
                  columns={[
                    {
                      title: '类别标识',
                      dataIndex: 'name',
                      key: 'name',
                      render: (name: string, category) => (
                        <Flex align="center" gap={8}>
                          <span
                            aria-hidden="true"
                            style={{
                              display: 'inline-block',
                              width: 10,
                              height: 10,
                              borderRadius: 2,
                              background: category.color,
                            }}
                          />
                          {name}
                        </Flex>
                      ),
                    },
                    {
                      title: '中文说明',
                      dataIndex: 'description',
                      key: 'description',
                      render: (description: string) => description || '—',
                    },
                    {
                      title: '目标数量',
                      dataIndex: 'objects',
                      key: 'objects',
                      width: 220,
                      render: (objects: number, category) => (
                        <Flex align="center" gap={8}>
                          <Typography.Text strong style={{ minWidth: 40 }}>
                            {objects.toLocaleString()}
                          </Typography.Text>
                          <span
                            aria-hidden="true"
                            style={{
                              flex: 1,
                              height: 6,
                              borderRadius: 3,
                              background: 'var(--ant-color-fill-secondary)',
                              overflow: 'hidden',
                            }}
                          >
                            <span
                              style={{
                                display: 'block',
                                height: '100%',
                                width: `${(100 * objects) / maxObjects}%`,
                                background: category.color,
                              }}
                            />
                          </span>
                        </Flex>
                      ),
                    },
                    {
                      title: '涉及图片',
                      dataIndex: 'images',
                      key: 'images',
                      render: (images: number) => images.toLocaleString(),
                    },
                  ]}
                />
                <Typography.Text type="secondary">
                  按已保存标注统计，同一张图片可计入多个类别。
                </Typography.Text>
              </>
            ) : (
              <Typography.Text type="secondary">暂无类别统计。</Typography.Text>
            )}
          </>
        ) : null}
      </Flex>
    )
  }
})
