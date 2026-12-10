import {
  Avatar,
  Badge,
  Button,
  Card,
  Descriptions,
  Dropdown,
  Empty,
  Flex,
  Input,
  Progress,
  Segmented,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import {
  Activity,
  Camera,
  Cpu,
  Ellipsis,
  Layers,
  Monitor,
  Plus,
  Search,
  Upload,
} from 'lucide-react'
import { derive, observe, state, view } from '../../lib/viewModel'
import { useNotices } from '../../components/controls'
import { manager } from '../accounts/session'
import { type Application, type Device, modes } from './types'

type Props = {
  devices: Device[]
  device?: Device
  onSelect?: (id: string) => void
  onCamera?: () => void
  onCreate?: () => void
  onEdit?: (app: Application) => void
  onResults?: (app: Application) => void
  onRelease?: (app: Application, action: 'publish' | 'withdraw') => void
}
function status(d: Device) {
  return (
    <Badge
      status={d.online ? 'success' : d.seen ? 'default' : 'warning'}
      text={d.online ? '在线' : d.seen ? '离线' : '待连接'}
    />
  )
}
function stage(a: Application, d: Device) {
  if (!a.published) return <Tag>{a.has_releases ? '已撤回' : '草稿'}</Tag>
  if (!d.online) return <Tag>设备离线</Tag>
  const applied = d.report.applied?.[a.id] === a.published
  return <Tag color={applied ? 'green' : 'blue'}>{applied ? '设备已接收' : '等待设备接收'}</Tag>
}
const gib = (v?: number) => (v == null ? '—' : (v / 2 ** 30).toFixed(1))
export default view<Props>((props) => {
  const toast = useNotices()
  const tab = state<'apps' | 'cameras' | 'resources'>('apps'),
    query = state('')
  const filtered = derive(() =>
    props.devices.filter((d) => d.name.toLowerCase().includes(query.value.trim().toLowerCase())),
  )
  observe(
    () => props.device?.id,
    () => {
      tab.value = props.device?.cameras.length ? 'apps' : 'cameras'
    },
    { immediate: true },
  )
  observe(
    () => props.device?.cameras.length,
    (count, old) => {
      if (old === 0 && count) tab.value = 'apps'
    },
  )
  return () => {
    const { device, devices } = props
    if (!device)
      return (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <Flex vertical gap={4}>
                <Typography.Text strong>尚未登记设备</Typography.Text>
                <Typography.Text type="secondary">
                  {manager.value
                    ? '登记工控机后，在设备端填入连接凭据，即可绑定摄像头和发布应用。'
                    : '请联系工作空间管理员登记工控机并绑定摄像头。'}
                </Typography.Text>
              </Flex>
            }
          />
        </Card>
      )
    return (
      <div className="inspection-directory">
        <Card size="small" title="设备列表" extra={<Tag>{devices.length}</Tag>}>
          <Flex vertical gap={12}>
            <Input
              allowClear
              prefix={<Search size={15} />}
              value={query.value}
              onChange={(e) => {
                query.value = e.target.value
              }}
              aria-label="搜索设备"
              placeholder="搜索设备"
            />
            <Flex
              component="nav"
              aria-label="设备列表"
              vertical
              gap={4}
              className="inspection-device-list"
            >
              {filtered.value.map((d) => (
                <Button
                  key={d.id}
                  type="text"
                  className="inspection-device-choice"
                  aria-pressed={d.id === device.id}
                  onClick={() => props.onSelect?.(d.id)}
                >
                  <Monitor size={17} />
                  <Flex vertical align="start">
                    <Typography.Text strong ellipsis>
                      {d.name}
                    </Typography.Text>
                    {status(d)}
                  </Flex>
                </Button>
              ))}
              {!filtered.value.length && (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的设备" />
              )}
            </Flex>
          </Flex>
        </Card>
        <Card className="inspection-device-detail">
          <Flex vertical gap={20}>
            <Flex gap={12} align="center">
              <Avatar
                shape="square"
                size={46}
                className="inspection-device-avatar"
                icon={<Monitor size={23} />}
              />
              <Flex vertical style={{ minWidth: 0 }} gap={3}>
                <Flex wrap gap={12} align="center">
                  <Typography.Title level={4} className="inspection-wrap" style={{ margin: 0 }}>
                    {device.name}
                  </Typography.Title>
                  {status(device)}
                </Flex>
                <Typography.Text type="secondary">
                  {device.seen
                    ? '最近上报 ' + new Date(device.seen * 1000).toLocaleString('zh-CN')
                    : '等待设备端首次连接'}
                </Typography.Text>
              </Flex>
            </Flex>
            <Segmented<'apps' | 'cameras' | 'resources'>
              aria-label="设备详情"
              value={tab.value}
              onChange={(v) => {
                tab.value = v
              }}
              options={[
                {
                  value: 'apps',
                  icon: <Layers size={15} />,
                  label: '应用部署 ' + device.applications.length,
                },
                {
                  value: 'cameras',
                  icon: <Camera size={15} />,
                  label: '摄像头 ' + device.cameras.length,
                },
                { value: 'resources', icon: <Activity size={15} />, label: '运行资源' },
              ]}
            />
            {tab.value === 'apps' ? (
              <>
                <Flex justify="space-between" align="center">
                  <Typography.Title level={5} style={{ margin: 0 }}>
                    设备应用
                  </Typography.Title>
                  {device.cameras.length > 0 && (
                    <Button
                      type="primary"
                      icon={<Plus size={15} />}
                      onClick={() => props.onCreate?.()}
                    >
                      创建应用
                    </Button>
                  )}
                </Flex>
                {device.applications.length ? (
                  <Table<Application>
                    size="middle"
                    rowKey="id"
                    dataSource={device.applications}
                    pagination={{ pageSize: 8, hideOnSinglePage: true }}
                    scroll={{ x: 550 }}
                    columns={[
                      {
                        title: '应用 / 摄像头',
                        key: 'name',
                        render: (_, a) => (
                          <Flex vertical align="start">
                            <Button
                              type="link"
                              className="inspection-name"
                              onClick={() => props.onEdit?.(a)}
                            >
                              {a.draft.name}
                            </Button>
                            <Typography.Text type="secondary">
                              {device.cameras.find((c) => c.id === a.draft.camera_id)?.name ?? '—'}{' '}
                              ·{' '}
                              {a.draft.definition.reference_check
                                ? '基准图比对'
                                : modes[a.draft.definition.mode]}
                            </Typography.Text>
                          </Flex>
                        ),
                      },
                      {
                        title: '部署状态',
                        width: 146,
                        render: (_, a) => (
                          <Flex vertical align="start" gap={4}>
                            {stage(a, device)}
                            <Typography.Text type="secondary">
                              {a.published ? '发布 v' + a.published : '草稿 v' + a.revision}
                              {a.published > 0 && a.revision !== a.published
                                ? ' · 草稿 v' + a.revision
                                : ''}
                            </Typography.Text>
                          </Flex>
                        ),
                      },
                      {
                        title: '操作',
                        width: 195,
                        render: (_, a) => (
                          <Space size={4}>
                            {a.has_releases && (
                              <Button type="link" size="small" onClick={() => props.onResults?.(a)}>
                                检测结果
                              </Button>
                            )}
                            {a.published !== a.revision && (
                              <Button
                                size="small"
                                icon={<Upload size={13} />}
                                onClick={() => props.onRelease?.(a, 'publish')}
                              >
                                发布
                              </Button>
                            )}
                            <Dropdown
                              trigger={['click']}
                              menu={{
                                items: [
                                  {
                                    key: 'edit',
                                    label: '配置应用',
                                    onClick: () => props.onEdit?.(a),
                                  },
                                  {
                                    key: 'copy',
                                    label: '复制应用 ID',
                                    onClick: async () => {
                                      try {
                                        await navigator.clipboard.writeText(a.id)
                                        toast.success('已复制 ID')
                                      } catch {
                                        toast.error('复制失败')
                                      }
                                    },
                                  },
                                  ...(a.published
                                    ? [
                                        {
                                          key: 'withdraw',
                                          label: '撤回发布',
                                          onClick: () => props.onRelease?.(a, 'withdraw'),
                                        },
                                      ]
                                    : []),
                                ],
                              }}
                            >
                              <Button
                                size="small"
                                type="text"
                                aria-label="更多应用操作"
                                icon={<Ellipsis size={17} />}
                              />
                            </Dropdown>
                          </Space>
                        ),
                      },
                    ]}
                  />
                ) : (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={
                      device.cameras.length
                        ? '尚未创建应用，选择检测模板后即可配置。'
                        : '请先绑定摄像头，再创建应用。'
                    }
                  >
                    {!device.cameras.length && manager.value && (
                      <Button
                        onClick={() => {
                          tab.value = 'cameras'
                          props.onCamera?.()
                        }}
                      >
                        绑定摄像头
                      </Button>
                    )}
                  </Empty>
                )}
              </>
            ) : tab.value === 'cameras' ? (
              <>
                <Flex align="center" justify="space-between">
                  <Typography.Title level={5} style={{ margin: 0 }}>
                    已绑定摄像头
                  </Typography.Title>
                  {manager.value && (
                    <Button
                      type="primary"
                      icon={<Plus size={15} />}
                      onClick={() => props.onCamera?.()}
                    >
                      绑定摄像头
                    </Button>
                  )}
                </Flex>
                {device.cameras.length ? (
                  <Table
                    rowKey="id"
                    size="middle"
                    dataSource={device.cameras}
                    pagination={{ pageSize: 8, hideOnSinglePage: true }}
                    columns={[
                      {
                        title: '摄像头名称',
                        render: (_, c) => (
                          <Space>
                            <Camera size={16} />
                            <Typography.Text className="inspection-wrap">{c.name}</Typography.Text>
                          </Space>
                        ),
                      },
                      {
                        title: '关联应用',
                        width: 120,
                        render: (_, c) =>
                          device.applications.filter((a) => a.draft.camera_id === c.id).length +
                          ' 个应用',
                      },
                    ]}
                  />
                ) : (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description="尚未绑定摄像头，支持 USB 摄像头和 RTSP 视频源"
                  />
                )}
              </>
            ) : (
              <>
                <Typography.Title level={5} style={{ margin: 0 }}>
                  设备资源
                </Typography.Title>
                <Descriptions
                  size="small"
                  column={1}
                  items={[
                    {
                      key: 'id',
                      label: '设备 ID',
                      children: (
                        <Typography.Text code copyable>
                          {device.id}
                        </Typography.Text>
                      ),
                    },
                  ]}
                />
                {device.seen ? (
                  <div className="inspection-metrics">
                    <Card size="small" title="CPU 使用率">
                      {device.report.cpu_percent == null ? (
                        '未报告'
                      ) : (
                        <Progress percent={device.report.cpu_percent} />
                      )}
                    </Card>
                    <Card size="small" title="已用 / 总内存">
                      {gib(device.report.memory_used)} / {gib(device.report.memory_total)} GiB
                    </Card>
                    {device.report.gpus?.length ? (
                      device.report.gpus.map((gpu, i) => (
                        <Card size="small" key={i} title={gpu.name}>
                          <Flex vertical gap={8}>
                            {gpu.utilization == null ? (
                              '利用率未知'
                            ) : (
                              <Progress percent={gpu.utilization} />
                            )}
                            {gpu.used_mib !== null && gpu.total_mib !== null && (
                              <Typography.Text type="secondary">
                                显存 {(gpu.used_mib / 1024).toFixed(1)} /{' '}
                                {(gpu.total_mib / 1024).toFixed(1)} GiB
                              </Typography.Text>
                            )}
                          </Flex>
                        </Card>
                      ))
                    ) : (
                      <Card size="small" title="GPU">
                        未报告
                      </Card>
                    )}
                  </div>
                ) : (
                  <Empty
                    image={<Cpu size={35} />}
                    styles={{ image: { height: 40 } }}
                    description="设备首次连接后会显示 CPU、内存和 GPU 的上报数据。"
                  />
                )}
              </>
            )}
          </Flex>
        </Card>
      </div>
    )
  }
})
