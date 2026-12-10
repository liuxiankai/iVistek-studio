import { Flex, Typography } from 'antd'
import { ListPlus } from 'lucide-react'
import { ActionButton, AlertBox } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { onDispose, state, view } from '../../lib/viewModel'
import { projectPath } from '../projects/api'
interface QueueReceipt {
  added: number
  existing: number
  trashed: number
}
type Props = {
  projectId: string
  runId: string
  baselineId: string
  total: number
  editable: boolean
} & { onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const busy = state(false),
    error = state('')
  const receipt = state<QueueReceipt | null>(null)
  const controller = new AbortController()
  async function enqueue() {
    if (busy.value || !props.editable || !props.total) return
    busy.value = true
    error.value = ''
    try {
      receipt.value = await request<QueueReceipt>(
        `${projectPath(props.projectId)}/validations/${props.runId}/new-issue-reviews?baseline=${encodeURIComponent(props.baselineId)}`,
        { method: 'POST', signal: controller.signal },
      )
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  onDispose(() => controller.abort())
  const bindings = { receipt, busy, error }
  return () => {
    const receipt = bindings.receipt.value
    const busy = bindings.busy.value
    const error = bindings.error.value
    const { total, projectId, runId, baselineId, editable } = props
    return (
      <>
        <div>
          <Flex align="center" justify="space-between" wrap gap="middle">
            <div>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {' 新增问题图片 '}
                <Typography.Text type="secondary">
                  {total}
                  {' 张'}
                </Typography.Text>
              </Typography.Title>
              <p>{'基准模型在这些图片上误检和漏检均为零，当前模型出现了误检或漏检。'}</p>
            </div>
            {total ? (
              <Flex wrap gap="small" align="center">
                <RouteLink
                  to={{
                    path: `/projects/${projectId}/validation`,
                    query: {
                      view: 'reviews',
                      run: runId,
                      new_issues_baseline: baselineId,
                      status: 'all',
                    },
                  }}
                  onClick={() => {
                    props.onClose?.()
                  }}
                >
                  {'查看新增问题复核'}
                </RouteLink>
                {editable && !receipt ? (
                  <ActionButton loading={busy} onClick={enqueue}>
                    <ListPlus size={16} />
                    {'将 '}
                    {total}
                    {' 张加入复核'}
                  </ActionButton>
                ) : null}
              </Flex>
            ) : null}
          </Flex>
          {error ? (
            <AlertBox type="error" showIcon={false} role="alert">
              {error}
            </AlertBox>
          ) : null}
          {receipt ? (
            <p role="status">
              {' 已加入 '}
              {receipt.added}
              {' 张 · 已在复核队列 '}
              {receipt.existing}
              {' 张 '}
              {receipt.trashed ? (
                <>
                  {' · 回收站跳过 '}
                  {receipt.trashed}
                  {' 张'}
                </>
              ) : null}
            </p>
          ) : null}
        </div>
      </>
    )
  }
})
