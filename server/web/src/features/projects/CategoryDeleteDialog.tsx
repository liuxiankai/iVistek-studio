import { Alert, Button, Flex, Typography } from 'antd'
import AppDialog from '../../components/AppDialog'
import { useNotices } from '../../components/Notices'
import { message, request } from '../../lib/http'
import { state, view } from '../../lib/viewModel'
import { type Category, categoryLabel, projectPath } from './api'

type Props = { projectId: string; category: Category } & {
  onClose?: (...args: []) => void
  onDeleted?: (...args: [id: string]) => void
}
export default view<Props>((props) => {
  const busy = state(false),
    error = state('')
  const notices = useNotices()
  async function remove() {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      await request(`${projectPath(props.projectId)}/categories/${props.category.id}`, {
        method: 'DELETE',
      })
      notices.success('类别已删除')
      props.onDeleted?.(props.category.id)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  const bindings = { busy, error }
  return () => {
    const busy = bindings.busy.value

    const error = bindings.error.value
    const { category } = props
    return (
      <>
        <AppDialog
          title="删除类别"
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <Typography.Text>确定删除「{categoryLabel(category)}」？</Typography.Text>
            <Typography.Text type="secondary">
              已被标注或数据集版本使用的类别不能删除。请先处理相关引用，也可以保留类别并修改说明。
            </Typography.Text>
            {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <Button
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              保留类别
            </Button>
            <Button danger type="primary" loading={busy} disabled={busy} onClick={remove}>
              确认删除类别
            </Button>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
