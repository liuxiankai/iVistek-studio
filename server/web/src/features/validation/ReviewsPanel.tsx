import { Card, Empty, Flex, Typography } from 'antd'
import { RefreshCw } from 'lucide-react'
import {
  ActionButton,
  AlertBox,
  DataTable,
  SelectInput,
  StatusTag,
} from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { runsModels } from '../accounts/session'
import { imageUrl, type Project, projectPath } from '../projects/api'
import { reviewLabels, type ReviewPage, type ValidationRun } from './api'
import { restoreReviewRow, useReviewReturn } from './reviewReturn'
type Props = { project: Project } & { onCompare?: (...args: [source: ValidationRun]) => void }
export default view<Props>((props) => {
  const route = activeRoute(),
    router = navigationService()
  const status = state('pending'),
    page = state(1),
    pageSize = state(48),
    result = state<ReviewPage | null>(null),
    loading = state(false),
    error = state('')
  const runId = derive(() => (typeof route.query.run === 'string' ? route.query.run : ''))
  const newIssuesBaseline = derive(() =>
    typeof route.query.new_issues_baseline === 'string'
      ? route.query.new_issues_baseline
      : undefined,
  )
  const saved = useReviewReturn((image, run) => ({
    view: 'reviews',
    status: status.value,
    page: page.value,
    pageSize: pageSize.value,
    index:
      result.value?.items.findIndex((item) => item.id === image && item.review.run_id === run) ??
      -1,
  }))
  let returning = saved?.view === 'reviews' ? saved : undefined
  let controller: AbortController | undefined
  let sourceRequest: AbortController | undefined
  const preparing = state(false)
  async function validateOtherModel() {
    sourceRequest?.abort()
    const current = new AbortController()
    sourceRequest = current
    preparing.value = true
    error.value = ''
    try {
      const source = await request<ValidationRun>(
        `${projectPath(props.project.id)}/validations/${encodeURIComponent(runId.value)}`,
        { signal: current.signal },
      )
      if (!current.signal.aborted) props.onCompare?.(source)
    } catch (cause) {
      if (!current.signal.aborted) error.value = message(cause)
    } finally {
      if (!current.signal.aborted) preparing.value = false
    }
  }
  async function load() {
    controller?.abort()
    const current = new AbortController()
    controller = current
    loading.value = true
    error.value = ''
    const query = new URLSearchParams({
      status: status.value,
      page: String(page.value),
      page_size: String(pageSize.value),
    })
    if (runId.value) query.set('run_id', runId.value)
    if (newIssuesBaseline.value) query.set('new_issues_baseline', newIssuesBaseline.value)
    try {
      const value = await request<ReviewPage>(`${projectPath(props.project.id)}/reviews?${query}`, {
        signal: current.signal,
      })
      if (current.signal.aborted) return
      const lastPage = Math.max(1, Math.ceil(value.total / pageSize.value))
      if (page.value > lastPage) {
        page.value = lastPage
        await load()
        return
      }
      result.value = value
      if (returning) {
        const position = returning
        returning = undefined
        await restoreReviewRow(position)
      }
    } catch (cause) {
      if (!current.signal.aborted) error.value = message(cause)
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }
  observe(
    [runId, newIssuesBaseline, () => route.query.status],
    () => {
      result.value = null
      sourceRequest?.abort()
      preparing.value = false
      page.value = returning?.page ?? 1
      const queryStatus = route.query.status
      status.value =
        typeof queryStatus === 'string' &&
        ['pending', 'all', 'corrected', 'confirmed', 'resolved'].includes(queryStatus)
          ? queryStatus
          : 'pending'
      if (returning) {
        status.value = returning.status
        pageSize.value = returning.pageSize
      }
      void load()
    },
    { immediate: true },
  )
  onDispose(() => {
    controller?.abort()
    sourceRequest?.abort()
  })
  function filterChanged(value: string) {
    void router.replace({ query: { ...route.query, status: value } })
  }
  function changePage(value: number) {
    page.value = value
    void load()
  }
  const bindings = {
    newIssuesBaseline,
    result,
    loading,
    runId,
    preparing,
    status,
    error,
    page,
    pageSize,
  }
  return () => {
    const newIssuesBaseline = bindings.newIssuesBaseline.value
    const result = bindings.result.value
    const loading = bindings.loading.value

    const runId = bindings.runId.value
    const preparing = bindings.preparing.value

    const status = bindings.status.value
    const error = bindings.error.value

    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const { project } = props
    return (
      <>
        <Card>
          <Flex component="section" vertical gap={16}>
            <Flex align="center" justify="space-between" wrap gap="middle">
              <div>
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  {newIssuesBaseline ? '新增问题复核' : '问题复核'}
                </Typography.Title>
                <p>
                  {result?.new_issues_baseline_name ? (
                    <>
                      {'对比基准 '}
                      {result.new_issues_baseline_name}
                      {' · '}
                    </>
                  ) : null}
                  {' 待复核 '}
                  {result?.counts.pending ?? 0}
                  {' 张 · 标注已修正 '}
                  {result?.counts.corrected ?? 0}
                  {' 张 · 标注无误 '}
                  {result?.counts.confirmed ?? 0}
                  {' 张 '}
                </p>
              </div>
              <Flex wrap gap="small" align="center">
                <ActionButton loading={loading} onClick={load}>
                  <RefreshCw size={14} />
                  {'刷新复核列表'}
                </ActionButton>
                {runId && !(project.archived || !runsModels(project)) ? (
                  <ActionButton loading={preparing} onClick={validateOtherModel}>
                    {'同条件验证其他模型'}
                  </ActionButton>
                ) : null}
                {runId && !(project.archived || !runsModels(project)) ? (
                  <ActionButton
                    type="primary"
                    onClick={() => {
                      router.push({
                        path: `/projects/${project.id}/datasets`,
                        query: { review: runId },
                      })
                    }}
                  >
                    {'创建迭代版本'}
                  </ActionButton>
                ) : null}
              </Flex>
            </Flex>
            <AlertBox type="info" showIcon={false}>
              {'标注无误的图片保留为模型误检或漏检案例。复核后再次保存标注，该图会回到待复核。'}
            </AlertBox>
            <Flex wrap align="center" gap={8}>
              <SelectInput
                style={{ width: 200 }}
                value={status}
                aria-label="复核状态筛选"
                options={[
                  { value: 'pending', label: '待复核' },
                  { value: 'corrected', label: '标注已修正' },
                  { value: 'confirmed', label: '标注无误' },
                  { value: 'resolved', label: '全部已复核' },
                  { value: 'all', label: '全部复核记录' },
                ]}
                onUpdateValue={filterChanged}
              />
              {newIssuesBaseline ? (
                <ActionButton
                  onClick={() => {
                    router.replace({ query: { view: 'reviews', run: runId, status } })
                  }}
                >
                  {'查看本次全部复核'}
                </ActionButton>
              ) : runId ? (
                <ActionButton
                  onClick={() => {
                    router.replace({ query: { view: 'reviews', status } })
                  }}
                >
                  {'查看全部来源'}
                </ActionButton>
              ) : null}
            </Flex>
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
            {!loading && !result?.items.length ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前没有匹配的复核图片" />
            ) : (
              <DataTable size="small" singleLine={false}>
                <thead>
                  <tr>
                    <th>{'图片'}</th>
                    <th>{'来源验证'}</th>
                    <th>{'原验证问题'}</th>
                    <th>{'复核状态'}</th>
                    <th>{'操作'}</th>
                  </tr>
                </thead>
                <tbody>
                  {(result?.items ?? []).map((item) => (
                    <tr
                      key={`${item.review.run_id}-${item.id}`}
                      data-review-row={item.review.run_id + '/' + item.id}
                    >
                      <td>
                        <Flex align="center" gap={10}>
                          <img
                            width={64}
                            height={48}
                            style={{ objectFit: 'contain' }}
                            src={imageUrl(project.id, item.id, 'thumbnail')}
                            alt=""
                            loading="lazy"
                          />
                          <Typography.Text ellipsis title={item.filename} style={{ maxWidth: 240 }}>
                            {item.filename}
                          </Typography.Text>
                        </Flex>
                      </td>
                      <td>
                        {!runId ? (
                          <RouteLink
                            to={{ query: { view: 'reviews', run: item.review.run_id, status } }}
                          >
                            {item.review.run_name}
                          </RouteLink>
                        ) : (
                          <>{item.review.run_name}</>
                        )}
                        <Typography.Text type="secondary" style={{ display: 'block' }}>
                          {item.review.model_name}
                          {' · '}
                          {item.review.dataset_name}
                        </Typography.Text>
                      </td>
                      <td>
                        {'误检 '}
                        {item.review.fp}
                        {' · 漏检 '}
                        {item.review.fn}
                      </td>
                      <td>
                        <StatusTag
                          size="small"
                          type={
                            item.review.status === 'pending'
                              ? 'warning'
                              : item.review.status === 'confirmed'
                                ? 'info'
                                : 'success'
                          }
                          bordered={false}
                        >
                          {reviewLabels[item.review.status]}
                        </StatusTag>
                        {item.review.stale ? (
                          <Typography.Text type="secondary">
                            {'标注更新后需再次复核'}
                          </Typography.Text>
                        ) : null}
                      </td>
                      <td>
                        <RouteLink
                          data-open-review
                          to={{
                            path: `/projects/${project.id}/annotate`,
                            query: {
                              review: item.review.run_id,
                              image: item.id,
                              new_issues_baseline: newIssuesBaseline,
                            },
                          }}
                        >
                          {project.archived || !runsModels(project) ? '查看标注' : '打开复核'}
                        </RouteLink>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            )}
            <PagePagination
              page={page}
              total={result?.total ?? 0}
              pageSize={pageSize}
              busy={loading}
              onChange={changePage}
              onSizeChange={(event) => {
                bindings.pageSize.value = event
                changePage(1)
              }}
            />
          </Flex>
        </Card>
      </>
    )
  }
})
