import { Disclosure } from '../../components/Disclosure'
import { Alert, Button, Card, Checkbox, Flex, Input, Skeleton, Table, Typography } from 'antd'

import { ImageOff, RefreshCw, RotateCcw, Search, Trash2, X } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { activeRoute, RouteLink } from '../../lib/navigation'
import { afterMount, derive, state, view } from '../../lib/viewModel'
import { managesProject } from '../accounts/session'
import { type Page, type Project, projectPath } from './api'
import ImageReferences from './ImageReferences'
type Retention = 'all' | 'reclaimable' | 'retained' | 'blocked'
interface Entry {
  id: string
  filename: string
  size_bytes: number
  can_purge?: boolean
  deleted_at: string
  retention?: Exclude<Retention, 'all'>
  reason?: string
  references: { kind: string; id: string; name: string; href?: string }[]
}
interface Summary {
  images: number
  bytes: number
  reclaimable: number
  retained?: number
  blocked?: number
}
interface PurgePreview {
  selected_count: number
  eligible_ids: string[]
  retained_count: number
  blocked_count: number
  estimated_bytes: number
  estimate_complete: boolean
  skipped: { id: string; filename: string; reason: string }[]
}
type Props = { project: Project } & { onChanged?: (...args: []) => void }
export default view<Props>((props) => {
  const route = activeRoute()
  const status = state<Retention>(route.query.reclaimable === 'true' ? 'reclaimable' : 'all')
  const filters: { key: Retention; label: string }[] = [
    { key: 'all', label: '全部图片' },
    { key: 'reclaimable', label: '可清理' },
    { key: 'retained', label: '历史引用保留' },
    { key: 'blocked', label: '暂不可清理' },
  ]
  const statusLabels: Record<string, string> = {
    reclaimable: '可清理',
    retained: '历史引用保留',
    blocked: '暂不可清理',
  }
  const inspecting = state<Entry>()
  const items = state<Entry[]>([]),
    selected = state<string[]>([]),
    total = state(0),
    page = state(1)
  const busy = state(false),
    error = state(''),
    outcome = state(''),
    confirming = state(false)
  const search = state(typeof route.query.search === 'string' ? route.query.search : '')
  const pageSize = state(12)
  const summary = state<Summary>()
  const preview = state<PurgePreview>()
  const importing = state(false)
  const failedImages = state<string[]>([])
  const purgeIds = state<string[]>([])
  const selectedBytes = derive(() =>
    items.value
      .filter((i) => selected.value.includes(i.id))
      .reduce((sum, i) => sum + i.size_bytes, 0),
  )
  const allSelected = derive(
    () => items.value.length > 0 && items.value.every((i) => selected.value.includes(i.id)),
  )
  function bytes(value: number) {
    if (value < 1024) return `${value} B`
    if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KiB`
    return value < 1024 ** 3
      ? `${(value / 1024 ** 2).toFixed(1)} MiB`
      : `${(value / 1024 ** 3).toFixed(2)} GiB`
  }
  async function choosePurge(ids: string[]) {
    if (busy.value || props.project.archived || !managesProject(props.project) || !ids.length)
      return
    purgeIds.value = [...ids]
    confirming.value = true
    await checkPurge()
  }
  async function checkPurge() {
    if (busy.value) return
    busy.value = true
    error.value = ''
    preview.value = undefined
    try {
      const result = await request<PurgePreview>(`${base}/purge-preview`, {
        method: 'POST',
        body: JSON.stringify({ image_ids: purgeIds.value }),
      })
      if (
        !Array.isArray(result.eligible_ids) ||
        result.eligible_ids.some((id) => !purgeIds.value.includes(id)) ||
        !Array.isArray(result.skipped) ||
        !Number.isFinite(result.estimated_bytes) ||
        result.selected_count !== purgeIds.value.length
      )
        throw new Error('清理预览不完整，请重新检查')
      preview.value = result
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  function toggleAll() {
    selected.value = allSelected.value ? [] : items.value.map((i) => i.id)
  }
  async function filter(value: Retention) {
    if (busy.value || confirming.value) return
    status.value = value
    await load(1)
  }
  function submitSearch() {
    if (!busy.value && !confirming.value) void load(1)
  }
  function clearSearch() {
    search.value = ''
    submitSearch()
  }
  function resetFilters() {
    search.value = ''
    void filter('all')
  }
  function resize(size: number) {
    if (busy.value || confirming.value) return
    pageSize.value = size
    void load(1)
  }
  function restorePreview() {
    if (!inspecting.value) return
    void act('restore', [inspecting.value.id])
    inspecting.value = undefined
  }
  const base = `${projectPath(props.project.id)}/recycle-bin`
  async function load(target = page.value) {
    busy.value = true
    error.value = ''
    try {
      const data = await request<
        Page<Entry> & {
          summary?: Summary
          importing?: boolean
        }
      >(
        `${base}?page=${target}&page_size=${pageSize.value}&status=${status.value}&reclaimable=${status.value === 'reclaimable'}&search=${encodeURIComponent(search.value.trim())}`,
      )
      summary.value = data.summary
      importing.value = !!data.importing
      items.value = data.items
      total.value = data.total
      page.value = target
      selected.value = []
    } catch (cause) {
      error.value = message(cause)
      items.value = []
      selected.value = []
      summary.value = undefined
      total.value = 0
    } finally {
      busy.value = false
    }
  }
  async function act(action: 'restore' | 'purge', ids = selected.value) {
    if (busy.value || props.project.archived || !managesProject(props.project) || !ids.length)
      return
    busy.value = true
    error.value = ''
    outcome.value = ''
    try {
      const data = await request<{
        restored_ids?: string[]
        results?: { state: string; released_bytes: number; error: string }[]
        skipped: { id: string; reason: string }[]
      }>(`${base}/${action}`, { method: 'POST', body: JSON.stringify({ image_ids: ids }) })
      outcome.value =
        action === 'restore'
          ? `已恢复 ${data.restored_ids?.length ?? 0} 张图片。`
          : `已完成 ${data.results?.filter((r) => r.state === 'completed').length ?? 0} 项文件清理；累计确认释放 ${bytes(data.results?.reduce((sum, r) => sum + r.released_bytes, 0) ?? 0)}。`
      const reasons = [
        ...data.skipped.map((r) => r.reason),
        ...(data.results ?? []).filter((r) => r.error).map((r) => r.error),
      ]
      if (reasons.length) outcome.value += ` 未完成：${reasons.join('；')}`
      confirming.value = false
      await load(page.value)
      if (!items.value.length && page.value > 1) await load(page.value - 1)
      props.onChanged?.()
    } catch (cause) {
      error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(() => load(1))
  const bindings = {
    total,
    summary,
    busy,
    confirming,
    error,
    outcome,
    importing,
    status,
    search,
    items,
    allSelected,
    selected,
    inspecting,
    failedImages,
    selectedBytes,
    page,
    pageSize,
    preview,
  }
  return () => {
    const total = bindings.total.value
    const summary = bindings.summary.value
    const busy = bindings.busy.value
    const confirming = bindings.confirming.value
    const error = bindings.error.value
    const outcome = bindings.outcome.value
    const importing = bindings.importing.value
    const status = bindings.status.value
    const search = bindings.search.value
    const items = bindings.items.value
    const allSelected = bindings.allSelected.value
    const selected = bindings.selected.value

    const inspecting = bindings.inspecting.value
    const failedImages = bindings.failedImages.value
    const selectedBytes = bindings.selectedBytes.value
    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const preview = bindings.preview.value
    const { project } = props
    return (
      <>
        <Flex vertical gap="middle">
          <Flex align="center" justify="space-between" wrap gap="middle">
            <Flex vertical gap={2}>
              <Typography.Title level={4} style={{ marginBlock: 0 }}>
                已删除图片 {summary?.images ?? total}
              </Typography.Title>
              <Typography.Text type="secondary">
                原图占用 {summary ? bytes(summary.bytes) : '—'} · 永久删除后释放空间
              </Typography.Text>
            </Flex>
            <Button
              icon={<RefreshCw size={16} />}
              disabled={busy || confirming}
              loading={busy}
              onClick={() => {
                load()
              }}
            >
              刷新
            </Button>
          </Flex>
          {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
          {outcome ? <Alert type="info" showIcon message={outcome} /> : null}
          {importing ? (
            <Alert type="info" showIcon message="项目正在导入图片，完成后可进行永久删除。" />
          ) : null}
          {status === 'retained' ? (
            <Alert
              type="info"
              showIcon
              message="这些图片仍被数据集版本、验证记录或 AI 候选记录使用。可恢复图片，或进入对应数据集查看「引用与删除影响」。删除版本后仍需回来单独确认清理原图。"
            />
          ) : null}
          {status === 'blocked' ? (
            <Alert
              type="info"
              showIcon
              message="任务占用或项目状态暂时阻止清理。完成任务或恢复项目后，点击刷新重新检查。"
            />
          ) : null}
          <Flex vertical gap="small">
            <Flex role="group" aria-label="回收站状态" gap="small" wrap>
              {(filters ?? []).map((item) => (
                <Button
                  key={item.key}
                  type={status === item.key ? 'primary' : 'default'}
                  aria-label={item.label}
                  aria-pressed={status === item.key}
                  disabled={busy || confirming}
                  onClick={() => {
                    void filter(item.key)
                  }}
                >
                  {item.label}
                  {summary ? (
                    <span style={{ marginInlineStart: 6, opacity: 0.75 }}>
                      {item.key === 'all' ? summary.images : (summary[item.key] ?? '—')}
                    </span>
                  ) : null}
                </Button>
              ))}
            </Flex>
            <form
              role="search"
              onSubmit={(event) => {
                event.preventDefault()
                submitSearch()
              }}
            >
              <Flex gap="small" align="center" wrap>
                <Input
                  value={search}
                  onChange={(event) => {
                    const value = event.currentTarget.value
                    bindings.search.value = value
                    if (!value) clearSearch()
                  }}
                  placeholder="搜索图片名称"
                  aria-label="搜索回收站图片"
                  allowClear
                  disabled={busy || confirming}
                  prefix={<Search size={16} />}
                  style={{ width: 320, maxWidth: '100%' }}
                />
                <Button htmlType="submit" disabled={busy || confirming}>
                  搜索
                </Button>
              </Flex>
            </form>
          </Flex>
          {!items.length && !error ? (
            busy ? (
              <Card size="small">
                <Skeleton active paragraph={{ rows: 4 }} />
              </Card>
            ) : (
              <Card size="small">
                <Flex vertical align="center" gap="small" style={{ paddingBlock: 24 }}>
                  <Trash2 size={34} color="var(--ant-color-text-quaternary)" />
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {search || status !== 'all' ? '没有符合条件的图片' : '回收站是空的'}
                  </Typography.Title>
                  <Typography.Text type="secondary">
                    {search || status !== 'all'
                      ? '试试其他名称，或查看全部图片。'
                      : '从图片数据中移除的图片会出现在这里。'}
                  </Typography.Text>
                  {search || status !== 'all' ? (
                    <Button disabled={busy} onClick={resetFilters}>
                      查看全部图片
                    </Button>
                  ) : null}
                </Flex>
              </Card>
            )
          ) : null}
          {items.length ? (
            <Table<Entry>
              size="small"
              rowKey="id"
              pagination={false}
              scroll={{ x: 'max-content' }}
              dataSource={items}
              columns={[
                {
                  title: (
                    <Flex align="center" gap={6}>
                      <Checkbox
                        checked={allSelected}
                        indeterminate={selected.length > 0 && !allSelected}
                        disabled={
                          busy || project.archived || !managesProject(project) || confirming
                        }
                        aria-label="全选当前页"
                        onChange={toggleAll}
                      />
                      <span>全选当前页</span>
                    </Flex>
                  ),
                  key: 'select',
                  width: 132,
                  render: (_, item) => (
                    <Checkbox
                      aria-label={`选择回收站图片 ${item.filename}`}
                      disabled={busy || project.archived || !managesProject(project) || confirming}
                      checked={selected.includes(item.id)}
                      onChange={(event) =>
                        (bindings.selected.value = event.target.checked
                          ? [...selected, item.id]
                          : selected.filter((id) => id !== item.id))
                      }
                    />
                  ),
                },
                {
                  title: '图片',
                  key: 'image',
                  render: (_, item) => (
                    <Flex align="center" gap="small">
                      <Button
                        aria-label={`查看图片 ${item.filename}`}
                        onClick={() => {
                          bindings.inspecting.value = item
                        }}
                        style={{ height: 'auto', padding: 0 }}
                      >
                        {!failedImages.includes(item.id) ? (
                          <img
                            width={64}
                            height={48}
                            style={{ objectFit: 'contain' }}
                            src={`/api${base}/${item.id}/thumbnail`}
                            alt=""
                            loading="lazy"
                            onError={() => {
                              failedImages.push(item.id)
                            }}
                          />
                        ) : (
                          <ImageOff size={24} />
                        )}
                      </Button>
                      <Flex vertical gap={2} style={{ minWidth: 0 }}>
                        <Typography.Text
                          strong
                          ellipsis
                          title={item.filename}
                          style={{ maxWidth: 220 }}
                        >
                          {item.filename}
                        </Typography.Text>
                        <Typography.Text type="secondary">{bytes(item.size_bytes)}</Typography.Text>
                      </Flex>
                    </Flex>
                  ),
                },
                {
                  title: '状态与引用',
                  key: 'status',
                  render: (_, item) => (
                    <Flex vertical gap={4}>
                      <span>
                        {statusLabels[item.retention ?? ''] ??
                          (item.references.length
                            ? '历史引用保留'
                            : item.can_purge
                              ? '可清理'
                              : '暂不可清理')}
                      </span>
                      {item.references[0] ? (
                        <Flex align="center" gap={4} wrap>
                          {item.references[0].kind === 'dataset_version' ? (
                            <RouteLink
                              to={`/projects/${project.id}/datasets?version=${item.references[0].id}`}
                            >
                              {'数据集：'}
                              {item.references[0].name}
                            </RouteLink>
                          ) : item.references[0].href ? (
                            <RouteLink to={item.references[0].href}>查看关联记录</RouteLink>
                          ) : (
                            <span>{item.references[0].name}</span>
                          )}
                          {item.references.length > 1 ? (
                            <Typography.Text type="secondary">
                              等 {item.references.length} 项
                            </Typography.Text>
                          ) : null}
                        </Flex>
                      ) : null}
                      <Button
                        type="link"
                        size="small"
                        style={{ alignSelf: 'flex-start', paddingInline: 0 }}
                        onClick={() => {
                          bindings.inspecting.value = item
                        }}
                      >
                        查看完整引用
                      </Button>
                    </Flex>
                  ),
                },
                {
                  title: '移除时间',
                  key: 'deleted',
                  render: (_, item) => (
                    <Flex vertical gap={2}>
                      <span>{new Date(item.deleted_at).toLocaleDateString('zh-CN')}</span>
                      <Typography.Text type="secondary">
                        {new Date(item.deleted_at).toLocaleTimeString('zh-CN', {
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                      </Typography.Text>
                    </Flex>
                  ),
                },
                {
                  title: '操作',
                  key: 'actions',
                  render: (_, item) =>
                    !(project.archived || !managesProject(project)) ? (
                      <Flex gap="small" align="center">
                        <Button
                          size="small"
                          icon={<RotateCcw size={15} />}
                          disabled={busy || confirming}
                          aria-label={`恢复图片 ${item.filename}`}
                          onClick={() => {
                            act('restore', [item.id])
                          }}
                        >
                          恢复
                        </Button>
                        <Button
                          type="text"
                          size="small"
                          danger
                          icon={<Trash2 size={17} />}
                          disabled={busy || confirming || !item.can_purge}
                          aria-label={`永久删除图片 ${item.filename}`}
                          onClick={() => {
                            choosePurge([item.id])
                          }}
                        />
                      </Flex>
                    ) : null,
                },
              ]}
            />
          ) : null}
          {selected.length ? (
            <Card size="small" role="region" aria-label="已选图片操作">
              <Flex align="center" justify="space-between" wrap gap="small">
                <Flex align="center" gap="small" wrap>
                  <Typography.Text strong>已选 {selected.length} 张</Typography.Text>
                  <Typography.Text type="secondary">{bytes(selectedBytes)} 原图</Typography.Text>
                  <Button
                    type="text"
                    size="small"
                    icon={<X size={14} />}
                    disabled={busy || confirming}
                    onClick={() => {
                      bindings.selected.value = []
                    }}
                  >
                    取消选择
                  </Button>
                </Flex>
                <Flex gap="small" wrap>
                  <Button
                    icon={<RotateCcw size={16} />}
                    disabled={busy || confirming}
                    onClick={() => {
                      act('restore')
                    }}
                  >
                    恢复所选图片
                  </Button>
                  <Button
                    danger
                    icon={<Trash2 size={16} />}
                    disabled={busy || confirming}
                    onClick={() => {
                      choosePurge(selected)
                    }}
                  >
                    永久删除所选图片
                  </Button>
                </Flex>
              </Flex>
            </Card>
          ) : null}
          {total ? (
            <PagePagination
              page={page}
              total={total}
              pageSize={pageSize}
              busy={busy || confirming}
              onChange={load}
              onSizeChange={resize}
            />
          ) : null}
          {inspecting ? (
            <AppDialog
              title={`图片引用：${inspecting.filename}`}
              onClose={() => {
                bindings.inspecting.value = undefined
              }}
            >
              <Flex vertical gap="middle">
                {inspecting.reason && <p>{inspecting.reason}</p>}
                <div>
                  <img
                    style={{
                      display: 'block',
                      maxWidth: '100%',
                      maxHeight: '50vh',
                      objectFit: 'contain',
                    }}
                    src={`/api${base}/${inspecting.id}/thumbnail`}
                    alt={inspecting.filename}
                  />
                </div>
                <ImageReferences
                  projectId={project.id}
                  imageId={inspecting.id}
                  onNavigate={() => {
                    bindings.inspecting.value = undefined
                  }}
                />
              </Flex>
              {!(project.archived || !managesProject(project)) ? (
                <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                  <Button disabled={busy} onClick={restorePreview}>
                    恢复这张图片
                  </Button>
                </Flex>
              ) : null}
            </AppDialog>
          ) : null}
          {confirming ? (
            <AppDialog
              title="永久删除图片"
              busy={busy}
              onClose={() => {
                bindings.confirming.value = false
              }}
            >
              <Flex vertical gap="middle">
                {busy && !preview ? <p>{'正在检查所选图片的引用与文件大小…'}</p> : null}
                {preview ? (
                  <>
                    <div>
                      <div>
                        <span>{'选中图片'}</span>
                        <strong>
                          {preview.selected_count}
                          {' 张'}
                        </strong>
                      </div>
                      <div>
                        <span>{'本次可删除'}</span>
                        <strong>
                          {preview.eligible_ids.length}
                          {' 张'}
                        </strong>
                      </div>
                      <div>
                        <span>{'保留或跳过'}</span>
                        <strong>
                          {preview.retained_count + preview.blocked_count}
                          {' 张'}
                        </strong>
                      </div>
                      <div>
                        <span>{preview.estimate_complete ? '预计释放' : '已核实的可释放空间'}</span>
                        <strong>{bytes(preview.estimated_bytes)}</strong>
                      </div>
                    </div>
                    {preview.eligible_ids.length ? (
                      <p>
                        {' 仅永久删除以上可删除的 '}
                        <strong>
                          {preview.eligible_ids.length}
                          {' 张'}
                        </strong>
                        {'图片及其当前标注，无法恢复。文件大小包含原图和缩略图，以执行结果为准。 '}
                      </p>
                    ) : (
                      <p>{'所选图片当前均不能永久删除，可以取消后查看保留原因或恢复图片。'}</p>
                    )}
                    {!preview.estimate_complete ? (
                      <p>{' 部分文件未能完整统计，空间估算不完整。 '}</p>
                    ) : null}
                    {preview.skipped.length ? (
                      <Disclosure
                        open
                        label={
                          <>
                            {'以下 '}
                            {preview.skipped.length}
                            {' 张图片本次不删除'}
                          </>
                        }
                      >
                        <ul>
                          {(preview.skipped ?? []).map((item) => (
                            <li key={item.id}>
                              <strong>{item.filename}</strong>
                              <span>{item.reason}</span>
                            </li>
                          ))}
                        </ul>
                      </Disclosure>
                    ) : null}
                    <p>
                      {
                        ' 确认时会再次检查引用。预览中需保留的图片，即使稍后解除引用，也不会加入本次删除。 '
                      }
                    </p>
                  </>
                ) : null}
                {error ? <Alert type="error" showIcon role="alert" message={error} /> : null}
              </Flex>
              <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
                <Button
                  disabled={busy}
                  onClick={() => {
                    bindings.confirming.value = false
                  }}
                >
                  取消
                </Button>
                <Button disabled={busy} onClick={checkPurge}>
                  重新检查
                </Button>
                <Button
                  danger
                  type="primary"
                  loading={busy}
                  disabled={busy || !preview?.eligible_ids.length}
                  onClick={() => {
                    if (preview) void act('purge', preview.eligible_ids)
                  }}
                >
                  确认永久删除
                </Button>
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
