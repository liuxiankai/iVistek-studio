import { Disclosure } from '../../components/Disclosure'
import {
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Progress,
  Row,
  Skeleton,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
} from 'antd'

import { RefreshCw } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox } from '../../components/controls'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { afterMount, derive, observe, state, view } from '../../lib/viewModel'
import TrainingStoragePanel from './TrainingStoragePanel'
interface NodeUsage {
  role: string
  service_id: string
  state: string
  directory?: string
  total_bytes?: number
  disk_free_bytes?: number
  complete?: boolean
  measured_at?: string
  buckets?: { path: string; files: number; bytes: number }[]
}
interface Transfer {
  id: string
  name: string
  direction: string
  state: string
  bytes: number | null
  exists: boolean | null
  expired: boolean
  expires_at: string | null
}
interface Overview {
  nodes: NodeUsage[]
  measured_at: string
  reclaimable_bytes: number
  reclaimable_images: number
  reclaimable_complete: boolean
  projects: {
    id: string
    name: string
    archived: boolean
    images: number
    trashed: number
    original_bytes: number
    datasets: number
    models: number
    model_bytes: number
  }[]
  transfers: Transfer[]
  purges: {
    image_id: string
    filename: string
    state: string
    released_bytes: number
    error: string
  }[]
}
type Props = {} & {}
export default view<Props>(() => {
  const data = state<Overview>(),
    busy = state(false),
    error = state(''),
    outcome = state(''),
    cleanIds = state<string[]>()
  const route = activeRoute(),
    router = navigationService()
  const section = state('overview')
  const tabs = [
    { key: 'overview', label: '空间概览' },
    { key: 'training', label: '训练缓存' },
    { key: 'transfers', label: '导入导出' },
    { key: 'history', label: '清理记录' },
  ]
  observe(
    () => route.query.section,
    (value) => {
      section.value = tabs.some((tab) => tab.key === value) ? String(value) : 'overview'
    },
    { immediate: true },
  )
  function switchSection(value: string) {
    void router.replace({ query: { ...route.query, section: value } })
  }
  const availableNodes = derive(
    () => data.value?.nodes.filter((n) => n.state === 'available') ?? [],
  )
  const totalBytes = derive(() =>
    availableNodes.value.reduce((sum, n) => sum + (n.total_bytes ?? 0), 0),
  )
  const expiredExports = derive(() => data.value?.transfers.filter((t) => t.expired) ?? [])
  const expiredBytes = derive(() =>
    expiredExports.value.reduce((sum, t) => sum + (t.bytes ?? 0), 0),
  )
  const incomplete = derive(() =>
    data.value?.nodes.some((n) => n.state !== 'available' || !n.complete),
  )
  function groups(node: NodeUsage) {
    const grouped = new Map<string, { name: string; bytes: number; files: number }>()
    for (const bucket of node.buckets ?? []) {
      const name = label(bucket.path)
      const group = grouped.get(name) ?? { name, bytes: 0, files: 0 }
      group.bytes += bucket.bytes
      group.files += bucket.files
      grouped.set(name, group)
    }
    return [...grouped.values()].sort((a, b) => b.bytes - a.bytes)
  }
  const roles: Record<string, string> = {
    platform: '平台数据',
    trainer: '训练服务',
    inference: '推理服务',
  }
  const states: Record<string, string> = {
    succeeded: '已完成',
    expired: '已过期',
    failed: '失败',
    cancelled: '已取消',
    queued: '排队中',
    running: '处理中',
    uploading: '上传中',
    completed: '已清理',
    pending: '待清理',
  }
  function bytes(value?: number | null) {
    if (value === undefined || value === null) return '未知'
    if (value < 1024) return `${value} B`
    if (value < 1024 ** 2) return `${(value / 1024).toFixed(2)} KiB`
    return value >= 1024 ** 3
      ? `${(value / 1024 ** 3).toFixed(2)} GiB`
      : `${(value / 1024 ** 2).toFixed(2)} MiB`
  }
  function label(path: string) {
    const labels: Record<string, string> = {
      'images/originals': '原始图片',
      'images/thumbnails': '缩略图',
      'images/staging': '导入暂存文件',
      'training/models': '平台模型权重',
      'training/exports': '模型导出文件',
      'training/packages': '训练数据包缓存',
      blobs: '训练端输入资源（数据包与权重）',
      '[root]': '数据库、配置及根目录文件',
      '[other]': '其他文件',
    }
    if (labels[path]) return labels[path]
    if (path.startsWith('project-transfers/')) return '项目导入导出包'
    if (path.startsWith('jobs/')) return '训练任务文件（解压图片、结果与日志）'
    if (path.startsWith('pretrained')) return '预训练模型缓存'
    if (path.startsWith('models')) return '模型文件'
    return '其他服务文件'
  }
  async function load() {
    busy.value = true
    error.value = ''
    try {
      data.value = await request<Overview>('/storage', { timeoutMs: 30000 })
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function cleanup() {
    if (busy.value || !cleanIds.value?.length) return
    busy.value = true
    error.value = ''
    try {
      const result = await request<{ results: { released_bytes: number; reason: string }[] }>(
        '/storage/clean-expired-exports',
        { method: 'POST', body: JSON.stringify({ transfer_ids: cleanIds.value }) },
      )
      outcome.value = `本次释放 ${bytes(result.results.reduce((sum, r) => sum + r.released_bytes, 0))}。${[...new Set(result.results.map((r) => r.reason))].join('；')}`
      cleanIds.value = undefined
      await load()
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function retry() {
    busy.value = true
    error.value = ''
    try {
      await request('/storage/retry-purges', { method: 'POST' })
      outcome.value = '已重试此前确认的文件清理，请查看清理记录。'
      await load()
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(load)
  const bindings = {
    busy,
    error,
    outcome,
    data,
    availableNodes,
    totalBytes,
    incomplete,
    expiredBytes,
    expiredExports,
    section,
    cleanIds,
  }
  return () => {
    const busy = bindings.busy.value
    const error = bindings.error.value
    const outcome = bindings.outcome.value
    const data = bindings.data.value
    const availableNodes = bindings.availableNodes.value
    const totalBytes = bindings.totalBytes.value
    const incomplete = bindings.incomplete.value
    const expiredBytes = bindings.expiredBytes.value
    const expiredExports = bindings.expiredExports.value
    const section = bindings.section.value
    const cleanIds = bindings.cleanIds.value

    return (
      <>
        <Flex vertical gap="middle">
          <Flex align="center" justify="space-between" wrap gap="middle">
            <Typography.Title level={2} style={{ margin: 0 }}>
              存储管理
            </Typography.Title>
            <Space wrap>
              {data && (
                <Typography.Text type="secondary">
                  统计于 {new Date(data.measured_at).toLocaleTimeString('zh-CN')}
                </Typography.Text>
              )}
              <Button icon={<RefreshCw size={15} />} loading={busy} onClick={load}>
                刷新统计
              </Button>
            </Space>
          </Flex>
          {error ? (
            <AlertBox type="error" showIcon={false}>
              {error}
            </AlertBox>
          ) : null}
          {outcome ? (
            <AlertBox type="info" showIcon={false}>
              {outcome}
            </AlertBox>
          ) : null}
          {data ? (
            <Row gutter={[16, 16]}>
              {[
                {
                  label: '服务文件占用',
                  value: availableNodes.length ? bytes(totalBytes) : '未知',
                  note: incomplete
                    ? '部分服务统计不完整'
                    : `已统计 ${availableNodes.length} 个服务`,
                  action: (
                    <Button size="small" type="link" onClick={() => switchSection('training')}>
                      清理训练缓存
                    </Button>
                  ),
                },
                {
                  label: '回收站可释放',
                  value: bytes(data.reclaimable_bytes),
                  note: `${data.reclaimable_images} 张图片${data.reclaimable_complete ? '' : ' · 估算不完整'}`,
                  action: section === 'overview' && (
                    <Button size="small" type="link" href="#storage-projects">
                      管理回收站
                    </Button>
                  ),
                },
                {
                  label: '过期导出包',
                  value: expiredExports.some((t) => t.bytes == null)
                    ? '统计不完整'
                    : bytes(expiredBytes),
                  note: `${expiredExports.length} 个包可清理`,
                  action: (
                    <Button size="small" type="link" onClick={() => switchSection('transfers')}>
                      查看导出包
                    </Button>
                  ),
                },
              ].map((item) => (
                <Col xs={24} md={8} key={item.label}>
                  <Card size="small" style={{ height: '100%' }}>
                    <Flex vertical gap={8}>
                      <Statistic title={item.label} value={item.value} />
                      <Flex justify="space-between" align="center" wrap gap="small">
                        <Typography.Text type="secondary">{item.note}</Typography.Text>
                        {item.action}
                      </Flex>
                    </Flex>
                  </Card>
                </Col>
              ))}
            </Row>
          ) : null}
          <nav aria-label="存储管理分类">
            <Space.Compact>
              {tabs.map((tab) => (
                <Button
                  key={tab.key}
                  color={section === tab.key ? 'primary' : 'default'}
                  variant={section === tab.key ? 'filled' : 'outlined'}
                  aria-current={section === tab.key ? 'page' : undefined}
                  onClick={() => switchSection(tab.key)}
                >
                  {tab.label}
                </Button>
              ))}
            </Space.Compact>
          </nav>
          <div hidden={section !== 'training'}>{<TrainingStoragePanel />}</div>
          {data ? (
            <>
              {section === 'overview' ? (
                <>
                  <Row gutter={[16, 16]} aria-label="空间分布">
                    {data.nodes.map((node) => {
                      const available = node.state === 'available'
                      const breakdown = groups(node).slice(0, 4)
                      return (
                        <Col xs={24} lg={8} key={node.role}>
                          <Card
                            style={{ height: '100%', display: 'flex', flexDirection: 'column' }}
                            styles={{ body: { flex: 1, display: 'flex', flexDirection: 'column' } }}
                            title={roles[node.role] ?? node.role}
                            extra={
                              <Tag
                                color={
                                  available ? (node.complete ? 'success' : 'warning') : 'default'
                                }
                              >
                                {available ? (node.complete ? '已统计' : '部分统计') : '暂不可用'}
                              </Tag>
                            }
                          >
                            {available ? (
                              <Flex vertical gap={14} flex={1}>
                                <Flex wrap justify="space-between" align="baseline" gap="small">
                                  <Typography.Text strong style={{ fontSize: 20 }}>
                                    {bytes(node.total_bytes)}
                                  </Typography.Text>
                                  <Typography.Text type="secondary">
                                    所在磁盘剩余 {bytes(node.disk_free_bytes)}
                                  </Typography.Text>
                                </Flex>
                                {breakdown.map((group) => (
                                  <Flex key={group.name} vertical gap={2}>
                                    <Flex align="baseline" justify="space-between" gap={8}>
                                      <Typography.Text>{group.name}</Typography.Text>
                                      <Typography.Text strong style={{ whiteSpace: 'nowrap' }}>
                                        {bytes(group.bytes)}
                                      </Typography.Text>
                                    </Flex>
                                    {node.total_bytes != null && node.total_bytes > 0 && (
                                      <Progress
                                        aria-label={group.name + '占本服务文件的比例'}
                                        percent={(100 * group.bytes) / node.total_bytes}
                                        showInfo={false}
                                        size="small"
                                        strokeColor="var(--ant-color-primary)"
                                      />
                                    )}
                                  </Flex>
                                ))}
                                {!node.complete && (
                                  <Typography.Text type="secondary">
                                    有目录未能完整统计，当前值仅包含已读取文件。
                                  </Typography.Text>
                                )}
                                <div style={{ marginTop: 'auto' }}>
                                  <Disclosure label="查看目录明细">
                                    <Flex vertical gap={8}>
                                      <Typography.Text code style={{ overflowWrap: 'anywhere' }}>
                                        {node.directory}
                                      </Typography.Text>
                                      <Table
                                        size="small"
                                        rowKey="path"
                                        dataSource={node.buckets ?? []}
                                        pagination={false}
                                        scroll={{ y: 240 }}
                                        columns={[
                                          {
                                            title: '目录',
                                            dataIndex: 'path',
                                            render: (path: string) => (
                                              <Typography.Text style={{ overflowWrap: 'anywhere' }}>
                                                {path}
                                              </Typography.Text>
                                            ),
                                          },
                                          {
                                            title: '文件数',
                                            dataIndex: 'files',
                                            align: 'right',
                                            width: 62,
                                          },
                                          {
                                            title: '占用',
                                            dataIndex: 'bytes',
                                            align: 'right',
                                            width: 92,
                                            render: bytes,
                                          },
                                        ]}
                                      />
                                    </Flex>
                                  </Disclosure>
                                </div>
                              </Flex>
                            ) : (
                              <Typography.Text type="secondary">
                                该服务暂不可访问或尚不支持存储统计，占用未知。
                              </Typography.Text>
                            )}
                          </Card>
                        </Col>
                      )
                    })}
                  </Row>
                  <Card id="storage-projects" title="项目与回收站" style={{ scrollMarginTop: 72 }}>
                    <Table<Overview['projects'][number]>
                      size="small"
                      rowKey="id"
                      dataSource={data.projects}
                      pagination={{ pageSize: 10, hideOnSinglePage: true }}
                      scroll={{ x: 720 }}
                      locale={{ emptyText: '暂无项目数据' }}
                      columns={[
                        {
                          title: '项目',
                          dataIndex: 'name',
                          render: (_, project) => (
                            <Space wrap>
                              <RouteLink to={`/projects/${project.id}`}>{project.name}</RouteLink>
                              {project.archived ? <Tag>已归档</Tag> : null}
                            </Space>
                          ),
                        },
                        {
                          title: '图片',
                          dataIndex: 'images',
                          align: 'right',
                          render: (n: number) => n.toLocaleString(),
                        },
                        { title: '数据集', dataIndex: 'datasets', align: 'right' },
                        {
                          title: '原图登记大小',
                          dataIndex: 'original_bytes',
                          align: 'right',
                          render: bytes,
                        },
                        {
                          title: '模型',
                          align: 'right',
                          render: (_, project) =>
                            `${project.models} 个 · ${bytes(project.model_bytes)}`,
                        },
                        {
                          title: '回收站',
                          dataIndex: 'trashed',
                          align: 'right',
                          render: (n: number) => `${n} 张`,
                        },
                        {
                          title: '操作',
                          align: 'right',
                          render: (_, project) => (
                            <RouteLink to={`/projects/${project.id}/recycle-bin`}>
                              图片回收站 →
                            </RouteLink>
                          ),
                        },
                      ]}
                    />
                  </Card>
                  <Disclosure label={<> {'统计范围与计算方式'} </>}>
                    <p>
                      {
                        ' 占用按文件长度统计，并非磁盘分配块数；最多缓存 30 秒。同一磁盘的剩余空间不要相加。项目登记大小包含回收站，不代表文件完整性检查。用户下载到其他目录的文件，以及未连接服务的目录不在统计范围。 '
                      }
                    </p>
                  </Disclosure>
                </>
              ) : null}
              {section === 'transfers' ? (
                <Card
                  title="项目导入导出包"
                  extra={
                    <ActionButton
                      type="primary"
                      disabled={busy || !expiredExports.length}
                      onClick={() => {
                        bindings.cleanIds.value = expiredExports.map((t) => t.id)
                      }}
                    >
                      {'清理列表中过期导出包'}
                    </ActionButton>
                  }
                >
                  <Flex vertical gap={12}>
                    <Typography.Text type="secondary">
                      最近 100 条任务 · 已完成导出包保留 24 小时，下载后重新计时
                    </Typography.Text>
                    <Table<Transfer>
                      dataSource={data.transfers}
                      size="small"
                      rowKey="id"
                      scroll={{ x: 620 }}
                      pagination={{ pageSize: 10, hideOnSinglePage: true }}
                      locale={{
                        emptyText: (
                          <Empty
                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                            description="暂无导入导出记录"
                          />
                        ),
                      }}
                      columns={[
                        { title: '项目', dataIndex: 'name' },
                        {
                          title: '方向',
                          dataIndex: 'direction',
                          render: (v: string) => (v === 'export' ? '导出' : '导入'),
                        },
                        {
                          title: '状态',
                          dataIndex: 'state',
                          render: (v: string) => <Tag>{states[v] ?? v}</Tag>,
                        },
                        {
                          title: '文件大小',
                          align: 'right',
                          render: (_, t) =>
                            t.exists === null
                              ? '未知'
                              : t.exists
                                ? bytes(t.bytes)
                                : '已清理 / 无文件',
                        },
                        {
                          title: '保留至',
                          dataIndex: 'expires_at',
                          render: (v: string | null) =>
                            v ? new Date(v).toLocaleString('zh-CN') : '—',
                        },
                      ]}
                    />
                  </Flex>
                </Card>
              ) : null}
              {section === 'history' ? (
                <Card
                  title="图片清理记录"
                  extra={
                    <ActionButton
                      disabled={busy || !data.purges.some((p) => p.state !== 'completed')}
                      onClick={retry}
                    >
                      {'重试未完成的文件清理'}
                    </ActionButton>
                  }
                >
                  <Flex vertical gap={12}>
                    <Typography.Text type="secondary">最近 50 条永久删除记录</Typography.Text>
                    <Table<Overview['purges'][number]>
                      dataSource={data.purges}
                      size="small"
                      rowKey="image_id"
                      scroll={{ x: 580 }}
                      pagination={{ pageSize: 10, hideOnSinglePage: true }}
                      locale={{
                        emptyText: (
                          <Empty
                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                            description="还没有永久删除记录"
                          />
                        ),
                      }}
                      columns={[
                        { title: '图片', dataIndex: 'filename' },
                        {
                          title: '状态',
                          dataIndex: 'state',
                          render: (v: string) => <Tag>{states[v] ?? v}</Tag>,
                        },
                        {
                          title: '累计确认释放',
                          dataIndex: 'released_bytes',
                          align: 'right',
                          render: bytes,
                        },
                        { title: '说明', dataIndex: 'error', render: (v: string) => v || '—' },
                      ]}
                    />
                    <Disclosure label={<> {'清理记录统计口径'} </>}>
                      <p>
                        {
                          ' 异常退出时释放量可能少计，重试不会重复计算已删除文件。训练缓存清理结果显示在操作完成提示中，本列表仅包含图片清理。 '
                        }
                      </p>
                    </Disclosure>
                  </Flex>
                </Card>
              ) : null}
            </>
          ) : busy ? (
            <Card aria-label="正在统计存储空间">
              <Skeleton active />
            </Card>
          ) : null}
          {cleanIds ? (
            <AppDialog
              title="清理过期导出包"
              busy={busy}
              onClose={() => {
                bindings.cleanIds.value = undefined
              }}
            >
              <Flex vertical gap="middle">
                <p>
                  {'清理 '}
                  {cleanIds.length}
                  {' 个过期导出包。原项目数据保留，之后可重新导出。'}
                </p>
                <p>{'刚被下载或尚未过期的包会跳过。'}</p>
                {error ? <AlertBox type="error">{error}</AlertBox> : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <ActionButton
                  disabled={busy}
                  onClick={() => {
                    bindings.cleanIds.value = undefined
                  }}
                >
                  {'取消'}
                </ActionButton>
                <ActionButton type="primary" disabled={busy} loading={busy} onClick={cleanup}>
                  {'确认清理'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
