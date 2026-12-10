import { Alert, Button, Flex, Typography } from 'antd'

import { ArrowUpRight, ChevronDown, GitBranch } from 'lucide-react'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { observe, onDispose, state, view } from '../../lib/viewModel'
import ReferenceList, { type DataReference } from '../projects/ReferenceList'
import { dateLabel } from '../projects/api'
import type { DatasetVersion } from './api'
interface References {
  items: DataReference[]
  total: number
  page: number
  page_size: number
}
type Props = { version: DatasetVersion; baseName?: string }
export default view<Props>((props) => {
  const expanded = state(false),
    busy = state(false),
    error = state('')
  const references = state<References>()
  let controller: AbortController | undefined
  async function load(page = 1) {
    controller?.abort()
    const active = new AbortController()
    controller = active
    busy.value = true
    error.value = ''
    references.value = undefined
    try {
      const result = await request<References>(
        `/projects/${props.version.project_id}/datasets/${props.version.id}/references?page=${page}`,
        { signal: active.signal },
      )
      if (!Array.isArray(result.items) || !Number.isInteger(result.total))
        throw new Error('关联信息不完整，请重试')
      if (!active.signal.aborted) references.value = result
    } catch (cause) {
      if (!active.signal.aborted) error.value = message(cause)
    } finally {
      if (!active.signal.aborted) busy.value = false
    }
  }
  function toggle() {
    expanded.value = !expanded.value
    if (expanded.value) void load()
  }
  observe(
    () => props.version.id,
    () => {
      controller?.abort()
      expanded.value = false
      references.value = undefined
      error.value = ''
      busy.value = false
    },
  )
  onDispose(() => controller?.abort())
  const bindings = { expanded, busy, error, references }
  return () => {
    const expanded = bindings.expanded.value
    const busy = bindings.busy.value
    const error = bindings.error.value
    const references = bindings.references.value
    const { version } = props
    return (
      <>
        <section aria-label="版本信息">
          <Flex wrap align="center" gap={12}>
            <time dateTime={version.created_at}>创建于 {dateLabel(version.created_at)}</time>
            {version.base_version_id && (
              <Flex wrap align="center" gap={6} style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
                <GitBranch size={14} aria-hidden="true" />
                来源版本
                <RouteLink
                  to={`/projects/${version.project_id}/datasets?version=${version.base_version_id}`}
                >
                  {({ href, navigate }) => (
                    <Typography.Link href={href} onClick={navigate}>
                      {props.baseName || '打开来源版本'}
                      <ArrowUpRight size={14} />
                    </Typography.Link>
                  )}
                </RouteLink>
              </Flex>
            )}
            <Button size="small" aria-expanded={expanded} onClick={toggle}>
              关联记录
              <ChevronDown size={14} />
            </Button>
          </Flex>
          {expanded ? (
            <div role="region" aria-label="版本关联记录">
              {busy ? <Typography.Text type="secondary">正在读取关联记录…</Typography.Text> : null}
              {error ? (
                <Alert
                  type="error"
                  showIcon
                  role="alert"
                  message={error}
                  action={
                    <Button
                      size="small"
                      onClick={() => {
                        load()
                      }}
                    >
                      重试关联查询
                    </Button>
                  }
                />
              ) : null}
              {references ? (
                <>
                  {references.total > 0 && (
                    <Typography.Text strong>关联记录（{references.total}）</Typography.Text>
                  )}
                  {!references.total ? (
                    <Typography.Text type="secondary">此版本暂无关联记录。</Typography.Text>
                  ) : null}
                  <ReferenceList items={references.items} />
                  {references.total > references.page_size ? (
                    <PagePagination
                      page={references.page}
                      total={references.total}
                      pageSize={references.page_size}
                      busy={busy}
                      onChange={load}
                    />
                  ) : null}
                </>
              ) : null}
            </div>
          ) : null}
        </section>
      </>
    )
  }
})
