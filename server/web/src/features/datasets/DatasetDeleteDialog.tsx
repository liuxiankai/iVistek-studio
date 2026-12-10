import { Alert, Button, Descriptions, Flex, Typography } from 'antd'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { HttpError, message, request } from '../../lib/http'
import { afterMount, state, view } from '../../lib/viewModel'
import ReferenceList, { type DataReference } from '../projects/ReferenceList'
interface ReferencePage {
  items: DataReference[]
  total: number
  page: number
  page_size: number
}
interface Impact {
  can_delete: boolean
  fingerprint: string
  image_count: number
  trashed_count: number
  retained_trashed_count: number
  reclaimable_images: number
  reclaimable_bytes: number
  reclaimable_complete: boolean
  importing: boolean
  archived: boolean
  references: ReferencePage
}
type Props = { projectId: string; versionId: string; name: string } & {
  onClose?: (...args: []) => void
  onDeleted?: (
    ...args: [
      result: {
        name: string
        reclaimable_images: number
        reclaimable_bytes: number
        reclaimable_complete: boolean
        recycle_href: string
      },
    ]
  ) => void
}
export default view<Props>((props) => {
  const data = state<Impact>(),
    busy = state(false),
    deleting = state(false),
    error = state('')
  const stale = state(false)
  const base = `/projects/${props.projectId}/datasets/${props.versionId}`
  function bytes(value: number) {
    if (value < 1024) return `${value} B`
    if (value < 1024 ** 2) return `${(value / 1024).toFixed(2)} KiB`
    return value < 1024 ** 3
      ? `${(value / 1024 ** 2).toFixed(2)} MiB`
      : `${(value / 1024 ** 3).toFixed(2)} GiB`
  }
  async function load() {
    busy.value = true
    error.value = ''
    data.value = undefined
    stale.value = false
    try {
      data.value = await request<Impact>(`${base}/deletion-preview`)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function references(page: number) {
    if (!data.value) return
    busy.value = true
    error.value = ''
    try {
      data.value.references = await request<ReferencePage>(`${base}/references?page=${page}`)
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function remove() {
    if (!data.value?.can_delete || busy.value || stale.value) return
    busy.value = true
    deleting.value = true
    error.value = ''
    try {
      const result = await request<{
        name: string
        reclaimable_images: number
        reclaimable_bytes: number
        reclaimable_complete: boolean
        recycle_href: string
      }>(`${base}/delete`, {
        method: 'POST',
        body: JSON.stringify({ fingerprint: data.value.fingerprint }),
      })
      props.onDeleted?.(result)
    } catch (cause) {
      error.value = message(cause)
      if (cause instanceof HttpError && [404, 409].includes(cause.status)) stale.value = true
    } finally {
      busy.value = false
      deleting.value = false
    }
  }
  afterMount(load)
  const bindings = { busy, data, error, stale, deleting }
  return () => {
    const busy = bindings.busy.value
    const data = bindings.data.value
    const error = bindings.error.value
    const stale = bindings.stale.value
    const deleting = bindings.deleting.value
    const { name } = props
    return (
      <>
        <AppDialog
          title="数据集引用与删除影响"
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <Typography.Text>
              检查版本「{name}」。删除后版本快照不可恢复，工作区图片和当前标注保留。
            </Typography.Text>
            {busy && !data ? (
              <Typography.Text type="secondary">正在检查引用与回收影响…</Typography.Text>
            ) : null}
            {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
            {data ? (
              <>
                {data.archived ? (
                  <Alert type="info" showIcon message="归档项目只读，不能删除版本。" />
                ) : null}
                {data.references.total ? (
                  <Alert
                    type="warning"
                    showIcon
                    message={
                      <>
                        有 {data.references.total}{' '}
                        项引用或占用，当前不能删除。已结束的训练和验证仍需保留版本以便追溯；不再需要的后续版本可先单独查看删除影响。
                      </>
                    }
                  />
                ) : (
                  <Typography.Text type="secondary">
                    当前没有训练、模型、验证、后续版本或打包任务阻止删除。
                  </Typography.Text>
                )}
                <ReferenceList
                  items={data.references.items}
                  onNavigate={() => {
                    props.onClose?.()
                  }}
                />
                {data.references.total > data.references.page_size ? (
                  <PagePagination
                    page={data.references.page}
                    pageSize={data.references.page_size}
                    total={data.references.total}
                    busy={busy}
                    onChange={references}
                  />
                ) : null}
                <Descriptions size="small" column={1} bordered={false}>
                  <Descriptions.Item label="涉及图片">
                    {data.image_count} 张，其中 {data.trashed_count} 张已在回收站
                  </Descriptions.Item>
                  <Descriptions.Item label="解除引用后">
                    {data.reclaimable_images} 张回收站图片可永久删除，可回收{' '}
                    {bytes(data.reclaimable_bytes)}
                    {data.reclaimable_complete ? '' : '（统计不完整，仅为已读取部分）'}
                  </Descriptions.Item>
                  <Descriptions.Item label="仍需保留">
                    {data.retained_trashed_count} 张仍需保留或等待任务结束
                  </Descriptions.Item>
                </Descriptions>
                {data.importing ? (
                  <Alert
                    type="info"
                    showIcon
                    message="项目存在导入任务，暂不计入可回收图片；结束后请刷新回收站。"
                  />
                ) : null}
                <Alert
                  type="warning"
                  showIcon
                  message="本次删除不释放原图空间"
                  description="之后需进入回收站另行确认永久删除；数据库文件也不一定立即缩小。"
                />
              </>
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <Button
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              关闭
            </Button>
            <Button disabled={busy} onClick={load}>
              重新检查影响
            </Button>
            <Button
              danger
              type="primary"
              disabled={busy || stale || !data?.can_delete}
              loading={deleting}
              onClick={remove}
            >
              确认删除版本
            </Button>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
