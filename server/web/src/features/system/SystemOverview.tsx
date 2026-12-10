import { RefreshCw, Server, Cpu, ScanLine } from 'lucide-react'
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Card,
  Col,
  Flex,
  Row,
  Skeleton,
  Space,
  Typography,
} from 'antd'
import { view } from '../../lib/viewModel'
import { useSystem } from './useSystem'

type Props = {} & {}
export default view<Props>(() => {
  const { services, expected, online, busy, error, updated, refresh } = useSystem()
  const labels = {
    platform: '平台管理',
    trainer: '模型训练',
    inference: '模型推理',
  }
  const icons = { platform: Server, trainer: Cpu, inference: ScanLine }
  const states = {
    online: '已连接',
    offline: '未连接',
    unauthorized: '认证失败',
    incompatible: '版本不匹配',
  }
  const descriptions = {
    platform: '管理项目、数据集、模型和工作空间',
    trainer: '执行训练任务，产生可追溯的模型版本',
    inference: '为模型验证与辅助标注提供推理服务',
  }
  const bindings = { busy, expected, online, error, services, updated }
  return () => {
    const busy = bindings.busy.value

    const expected = bindings.expected.value
    const online = bindings.online.value
    const error = bindings.error.value
    const services = bindings.services.value
    const updated = bindings.updated.value

    return (
      <Flex vertical gap={20}>
        <Flex align="center" justify="space-between" wrap gap="middle">
          <Typography.Title level={2} style={{ margin: 0 }}>
            运行状态
          </Typography.Title>
          <Button icon={<RefreshCw size={16} />} loading={busy} onClick={refresh}>
            {busy ? '正在检查' : '刷新状态'}
          </Button>
        </Flex>
        <Card>
          <Flex align="center" justify="space-between" wrap gap="middle">
            <Flex vertical gap={6}>
              <Typography.Text type="secondary">服务连接状态</Typography.Text>
              <Typography.Title level={3} style={{ margin: 0 }}>
                {expected.length
                  ? `${online} / ${expected.length} 已连接`
                  : error
                    ? '无法读取状态'
                    : '等待服务响应'}
              </Typography.Title>
            </Flex>
            <Flex vertical align="end" gap={4}>
              <Typography.Text>每 5 秒自动检查</Typography.Text>
              <Typography.Text type="secondary">
                {updated
                  ? '上次成功检查 ' + updated.toLocaleTimeString('zh-CN', { hour12: false })
                  : '等待首次成功检查'}
              </Typography.Text>
            </Flex>
          </Flex>
        </Card>
        {error && <Alert type="error" showIcon role="alert" title={error} />}
        {expected.length ? (
          <Row gutter={[16, 16]}>
            {expected.map((role) => {
              const service = services.find((item) => item.role === role)
              const Icon = icons[role]
              const status = !service
                ? 'default'
                : service.state === 'online'
                  ? 'success'
                  : service.state === 'offline'
                    ? 'error'
                    : 'warning'
              return (
                <Col xs={24} md={8} key={role}>
                  <article aria-label={labels[role]} style={{ height: '100%' }}>
                    <Card
                      style={{ height: '100%' }}
                      title={
                        <Space>
                          <Avatar
                            shape="square"
                            style={{
                              background: 'var(--ant-color-primary-bg)',
                              color: 'var(--ant-color-primary)',
                            }}
                            icon={<Icon size={17} />}
                          />
                          {labels[role]}
                        </Space>
                      }
                      extra={
                        <Badge
                          status={status}
                          text={service ? states[service.state] : '状态未知'}
                        />
                      }
                    >
                      <Flex vertical gap={12}>
                        <Typography.Text>{descriptions[role]}</Typography.Text>
                        {service && (
                          <Flex vertical gap={2}>
                            <Typography.Text type="secondary">服务标识</Typography.Text>
                            <Typography.Text code style={{ overflowWrap: 'anywhere' }}>
                              {service.service_id}
                            </Typography.Text>
                          </Flex>
                        )}
                      </Flex>
                    </Card>
                  </article>
                </Col>
              )
            })}
          </Row>
        ) : (
          !error && (
            <Card>
              <Skeleton active paragraph={{ rows: 2 }} />
            </Card>
          )
        )}
      </Flex>
    )
  }
})
