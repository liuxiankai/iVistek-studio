import { Button, Flex, Image, Progress, Table, Tag, Typography } from 'antd'
import { MediaName } from '../../components/MediaTile'
import { imageUrl } from '../projects/api'
import { aiStates, type AIItem, type AIJob } from './api'

const statusColors: Record<string, string> = {
  queued: 'default',
  running: 'processing',
  succeeded: 'success',
  partial: 'warning',
  failed: 'error',
  interrupted: 'warning',
}

type Props = {
  projectId: string
  job: AIJob
  busy: boolean
  readonly?: boolean
  onCancel: () => void
  onReview: (item: AIItem) => void
  onRetry: (item: AIItem) => void
}

export default function AIJobResults({
  projectId,
  job,
  busy,
  readonly,
  onCancel,
  onReview,
  onRetry,
}: Props) {
  const running = ['running', 'queued'].includes(job.state)
  const items = job.items
  const processed = items.filter((item) => !['running', 'queued'].includes(item.state)).length
  const pending = items.filter((item) => item.state === 'succeeded' && !item.reviewed).length
  const percent = items.length ? Math.round((100 * processed) / items.length) : 0
  return (
    <Flex vertical gap={16}>
      <Flex align="center" justify="space-between" wrap gap="small">
        <Flex align="center" wrap gap="small">
          <Typography.Text strong>{job.model}</Typography.Text>
          <Tag color={statusColors[job.state]}>{aiStates[job.state] ?? job.state}</Tag>
        </Flex>
        {running && (
          <Button size="small" disabled={busy} onClick={onCancel}>
            取消任务
          </Button>
        )}
      </Flex>
      <Flex vertical gap={4}>
        <Flex wrap justify="space-between" gap="small">
          <Typography.Text>
            已处理 {processed} / {items.length} 张
          </Typography.Text>
          <Typography.Text type="secondary">{pending} 张待审核</Typography.Text>
        </Flex>
        <Progress
          percent={percent}
          showInfo={false}
          status={running ? 'active' : job.state === 'succeeded' ? 'success' : 'normal'}
          strokeColor={
            !running && job.state !== 'succeeded' ? 'var(--ant-color-text-tertiary)' : undefined
          }
        />
      </Flex>
      <Table<AIItem>
        size="small"
        rowKey="id"
        dataSource={items}
        pagination={false}
        scroll={{ x: 480, y: 440 }}
        columns={[
          {
            title: '图片',
            key: 'image',
            render: (_, item) => (
              <Flex align="center" gap={10}>
                <Image
                  preview={false}
                  width={62}
                  height={44}
                  style={{ objectFit: 'contain', background: 'var(--ant-color-fill-quaternary)' }}
                  src={imageUrl(projectId, item.image_id, 'thumbnail')}
                  alt=""
                />
                <Flex vertical style={{ minWidth: 0, flex: 1 }}>
                  <MediaName name={item.filename} />
                  {item.error && <Typography.Text type="danger">{item.error}</Typography.Text>}
                  {item.result.usage && (
                    <Typography.Text type="secondary">
                      Token（输入 / 输出） {item.result.usage.prompt_tokens ?? '未知'} /{' '}
                      {item.result.usage.completion_tokens ?? '未知'}
                    </Typography.Text>
                  )}
                </Flex>
              </Flex>
            ),
          },
          {
            title: '状态',
            key: 'state',
            width: 100,
            render: (_, item) => (
              <Flex vertical align="start" gap={2}>
                <Tag color={statusColors[item.state]}>{aiStates[item.state] ?? item.state}</Tag>
                <Typography.Text type="secondary">
                  {item.reviewed
                    ? '已审核'
                    : item.state === 'succeeded'
                      ? '待审核'
                      : `尝试 ${item.attempts} 次`}
                </Typography.Text>
              </Flex>
            ),
          },
          {
            title: '操作',
            key: 'action',
            width: 144,
            render: (_, item) => {
              if (item.state === 'succeeded' && !item.reviewed)
                return (
                  <Button size="small" disabled={busy || readonly} onClick={() => onReview(item)}>
                    审核候选
                  </Button>
                )
              if (['failed', 'interrupted'].includes(item.state))
                return (
                  <Button size="small" disabled={busy || readonly} onClick={() => onRetry(item)}>
                    重试（可能计费）
                  </Button>
                )
              return <Typography.Text type="secondary">—</Typography.Text>
            },
          },
        ]}
      />
    </Flex>
  )
}
