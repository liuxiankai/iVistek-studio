import { Typography } from 'antd'
import { ActionButton, AlertBox } from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { observe, state, view } from '../../lib/viewModel'
import ReferenceList, { type DataReference } from './ReferenceList'
interface References {
  items: DataReference[]
  total: number
  page: number
  page_size: number
  can_purge: boolean
  importing: boolean
  archived: boolean
  image: { deleted_at: string | null; filename?: string }
}
type Props = {
  projectId: string
  imageId: string
  showLocation?: boolean
  compact?: boolean
} & { onNavigate?: (...args: []) => void }
export default view<Props>((props) => {
  const data = state<References>(),
    busy = state(false),
    error = state('')
  let generation = 0
  async function load(page = 1) {
    const current = ++generation
    busy.value = true
    error.value = ''
    data.value = undefined
    try {
      const result = await request<References>(
        `/projects/${props.projectId}/images/${props.imageId}/references?page=${page}`,
      )
      if (!result.image || !Array.isArray(result.items) || typeof result.total !== 'number') {
        throw new Error('引用信息格式不完整，请刷新后重试')
      }
      if (current === generation) data.value = result
    } catch (cause) {
      if (current === generation) error.value = message(cause)
    } finally {
      if (current === generation) busy.value = false
    }
  }
  observe(
    () => [props.projectId, props.imageId],
    () => load(),
    { immediate: true },
  )
  const bindings = { busy, error, data }
  return () => {
    const busy = bindings.busy.value
    const error = bindings.error.value
    const data = bindings.data.value
    const { compact, showLocation, projectId, imageId } = props
    return (
      <>
        <section aria-label="图片引用关系">
          <Typography.Title level={5} style={{ marginBlock: 0 }}>
            {compact ? '引用记录' : '引用关系与保留原因'}
          </Typography.Title>
          {busy ? <p>{'正在检查引用…'}</p> : null}
          {error ? (
            <AlertBox type="error" showIcon={false}>
              {'引用暂不可读取：'}
              {error}
              <ActionButton
                onClick={() => {
                  load()
                }}
              >
                {'重试引用检查'}
              </ActionButton>
            </AlertBox>
          ) : null}
          {data ? (
            <>
              {showLocation ? (
                <div>
                  <p>{'此处展示版本冻结的标注，原图与项目共用。'}</p>
                  {!data.image.deleted_at ? (
                    <RouteLink
                      to={`/projects/${projectId}/annotate?image=${imageId}`}
                      onClick={() => {
                        props.onNavigate?.()
                      }}
                    >
                      {'查看当前图片与标注'}
                    </RouteLink>
                  ) : (
                    <RouteLink
                      to={{
                        path: `/projects/${projectId}/recycle-bin`,
                        query: { search: data.image.filename },
                      }}
                      onClick={() => {
                        props.onNavigate?.()
                      }}
                    >
                      {'在回收站查找此图片'}
                    </RouteLink>
                  )}
                </div>
              ) : null}
              {compact ? (
                <p>{data.total ? `共 ${data.total} 项引用` : '暂无引用记录'}</p>
              ) : (
                <>
                  {data.total ? (
                    <p>
                      {' 共 '}
                      {data.total}
                      {' 项引用。训练、模型和验证记录可能通过数据集版本间接使用此图片。 '}
                    </p>
                  ) : (
                    <p>
                      {' 无历史引用。'}
                      {data.image.deleted_at
                        ? '当前图片位于回收站。'
                        : '如不再需要，可先移入回收站。'}
                    </p>
                  )}
                  {data.archived ? (
                    <p>{'归档项目只读，不能永久删除图片。'}</p>
                  ) : data.importing ? (
                    <p>{'项目仍有导入任务，暂不能永久删除图片。'}</p>
                  ) : data.can_purge ? (
                    <p>{'当前可在回收站选择永久删除；执行时会再次核对引用。'}</p>
                  ) : null}
                </>
              )}
              <ReferenceList
                items={data.items}
                onNavigate={() => {
                  props.onNavigate?.()
                }}
              />
              {compact && data.total > data.page_size ? (
                <div>
                  <ActionButton
                    size="small"
                    disabled={busy || data.page === 1}
                    onClick={() => {
                      load(data.page - 1)
                    }}
                  >
                    {'上一页'}
                  </ActionButton>
                  <span>
                    {data.page}
                    {' / '}
                    {Math.ceil(data.total / data.page_size)}
                  </span>
                  <ActionButton
                    size="small"
                    disabled={busy || data.page * data.page_size >= data.total}
                    onClick={() => {
                      load(data.page + 1)
                    }}
                  >
                    {'下一页'}
                  </ActionButton>
                </div>
              ) : data.total > data.page_size ? (
                <PagePagination
                  page={data.page}
                  pageSize={data.page_size}
                  total={data.total}
                  busy={busy}
                  onChange={load}
                />
              ) : null}
            </>
          ) : null}
        </section>
      </>
    )
  }
})
