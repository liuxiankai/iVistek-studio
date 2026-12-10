import { Flex } from 'antd'
import AppDialog from '../../components/AppDialog'
import { ActionButton, AlertBox } from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, onDispose, state, view } from '../../lib/viewModel'
import { type Page, projectPath } from '../projects/api'
import type { ResultCard } from './api'

type Props = {
  projectId: string
  runId: string
  kind?: string
  category?: string | null
  categoryLabel?: string
  imageId?: string
} & {
  onClose?: (...args: []) => void
  onAdded?: (...args: [result: { added: number; existing: number; total: number }]) => void
}
export default view<Props>((props) => {
  const loading = state(true),
    busy = state(false),
    total = state(0),
    error = state('')
  const controller = new AbortController()
  const kind = props.kind && props.kind !== 'all' ? props.kind : 'problems'
  async function submit() {
    if (busy.value || !total.value) return
    busy.value = true
    error.value = ''
    try {
      props.onAdded?.(
        await request<{ added: number; existing: number; total: number }>(
          `${projectPath(props.projectId)}/validations/${props.runId}/reviews`,
          {
            method: 'POST',
            body: JSON.stringify({
              kind,
              category: props.category || null,
              image_id: props.imageId || null,
            }),
            signal: controller.signal,
          },
        ),
      )
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(async () => {
    try {
      if (props.imageId) total.value = 1
      else {
        const query = new URLSearchParams({ kind })
        if (props.category) query.set('category', props.category)
        total.value = (
          await request<Page<ResultCard>>(
            `${projectPath(props.projectId)}/validations/${props.runId}/images?${query}`,
            { signal: controller.signal },
          )
        ).total
      }
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
    }
  })
  onDispose(() => controller.abort())
  const bindings = { busy, loading, total, error }
  return () => {
    const busy = bindings.busy.value

    const loading = bindings.loading.value
    const total = bindings.total.value
    const error = bindings.error.value
    const { categoryLabel } = props
    return (
      <>
        <AppDialog
          title="加入问题复核"
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            {categoryLabel || kind !== 'problems' ? (
              <p>
                <strong>
                  {categoryLabel || '全部类别'}
                  {' · '}
                  {kind === 'false_positive'
                    ? '误检'
                    : kind === 'false_negative'
                      ? '漏检'
                      : '误检与漏检'}
                </strong>
              </p>
            ) : null}
            <p>
              {loading
                ? '正在统计图片…'
                : `将当前条件下的 ${total} 张问题图片加入复核列表，已加入的图片自动跳过。`}
            </p>
            <p>
              {
                ' 复核时编辑当前工作区标注，并保留来源模型与验证记录。完成修正后，创建新的数据集版本用于后续训练或验证。 '
              }
            </p>
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <ActionButton
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              {'取消'}
            </ActionButton>
            <ActionButton
              type="primary"
              loading={busy}
              disabled={loading || busy || !total}
              onClick={submit}
            >
              {'加入复核列表'}
            </ActionButton>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
