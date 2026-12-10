import { Flex, Typography } from 'antd'
import { ArrowRight, ChevronRight } from 'lucide-react'
import PagePagination from '../../components/PagePagination'
import { ActionButton, AlertBox, SelectInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { imageUrl, projectPath } from '../projects/api'
import ComparisonImageDialog from './ComparisonImageDialog'
import { type Comparison, type ReviewOutcome, type ReviewedComparison, outcomeLabels } from './api'

type Props = { projectId: string; comparison: Comparison } & { onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const kind = state<'all' | 'remaining' | ReviewOutcome>('all')
  const page = state(1),
    pageSize = state(24)
  const result = state<ReviewedComparison | null>(null),
    busy = state(true),
    error = state('')
  const opened = state('')
  const index = derive(
    () => result.value?.images.items.findIndex((i) => i.image_id === opened.value) ?? -1,
  )
  const total = derive(() =>
    Object.values(result.value?.counts ?? {}).reduce((sum, n) => sum + n, 0),
  )
  const filters = derive(() => [
    { value: 'all', label: '全部样本' },
    { value: 'remaining', label: '仍有误检或漏检' },
    ...Object.entries(outcomeLabels).map(([value, label]) => ({ value, label })),
  ])
  let controller: AbortController | undefined
  async function load() {
    controller?.abort()
    const current = new AbortController()
    controller = current
    busy.value = true
    error.value = ''
    opened.value = ''
    const query = new URLSearchParams({
      baseline: props.comparison.baseline.id,
      kind: kind.value,
      page: String(page.value),
      page_size: String(pageSize.value),
    })
    try {
      const data = await request<ReviewedComparison>(
        `${projectPath(props.projectId)}/validations/${props.comparison.candidate.id}/review-comparison?${query}`,
        { signal: current.signal },
      )
      if (current.signal.aborted) return
      result.value = data
      page.value = Math.min(page.value, Math.max(1, Math.ceil(data.images.total / pageSize.value)))
    } catch (cause) {
      if (!current.signal.aborted) error.value = message(cause)
    } finally {
      if (!current.signal.aborted) busy.value = false
    }
  }
  observe([kind, page, pageSize], load, { immediate: true })
  onDispose(() => controller?.abort())
  const bindings = { busy, result, error, total, kind, page, filters, opened, pageSize, index }
  return () => {
    const busy = bindings.busy.value
    const result = bindings.result.value
    const error = bindings.error.value
    const total = bindings.total.value
    const kind = bindings.kind.value
    const page = bindings.page.value
    const filters = bindings.filters.value

    const opened = bindings.opened.value
    const pageSize = bindings.pageSize.value
    const index = bindings.index.value
    const { projectId, comparison } = props
    return (
      <>
        <section aria-label="标注无误样本对比" aria-busy={busy}>
          <Flex align="center" justify="space-between" wrap gap="middle">
            <div>
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                {'复核后的模型表现'}
              </Typography.Title>
              {result && !error && total ? (
                <p>
                  {' 可对比 '}
                  {total}
                  {' 张 · 当前无误检漏检 '}
                  {result.counts.clear}
                  {' 张 · 仍有问题 '}
                  {total - result.counts.clear}
                  {' 张 '}
                </p>
              ) : null}
            </div>
            <SelectInput
              value={kind}
              onUpdateValue={(value) => {
                bindings.kind.value = value
                bindings.page.value = 1
              }}
              aria-label="复核样本变化筛选"
              options={filters}
              disabled={!!result && !total && !error}
            />
          </Flex>
          {error ? (
            <AlertBox type="error" showIcon={false} role="alert">
              {error}
              <ActionButton size="tiny" onClick={load}>
                {'重新加载'}
              </ActionButton>
            </AlertBox>
          ) : busy ? (
            <p role="status">{'正在读取复核样本…'}</p>
          ) : result ? (
            <>
              {result.images.items.length ? (
                <div role="table" aria-label="逐图误检漏检变化">
                  <div role="row">
                    <span role="columnheader">{'图片'}</span>
                    <span role="columnheader">{'误检 · 基准 → 当前'}</span>
                    <span role="columnheader">{'漏检 · 基准 → 当前'}</span>
                    <span role="columnheader">{'变化'}</span>
                    <span role="columnheader" />
                  </div>
                  {(result.images.items ?? []).map((item) => (
                    <div key={item.image_id} role="row">
                      <div role="cell">
                        <img
                          width={64}
                          height={48}
                          style={{ objectFit: 'contain' }}
                          src={imageUrl(projectId, item.image_id, 'thumbnail')}
                          alt=""
                          loading="lazy"
                        />
                        <strong>{item.filename}</strong>
                      </div>
                      {(['fp', 'fn'] as const).map((metric) => (
                        <div key={metric} role="cell">
                          <span>{item.baseline[metric]}</span>
                          <ArrowRight size={13} aria-hidden="true" />
                          <b>{item.candidate[metric]}</b>
                        </div>
                      ))}
                      <div role="cell">
                        <span>{outcomeLabels[item.outcome]}</span>
                      </div>
                      <div role="cell">
                        <ActionButton
                          text
                          aria-label={'并排查看 ' + item.filename}
                          onClick={() => {
                            bindings.opened.value = item.image_id
                          }}
                        >
                          {'并排查看'}
                          <ChevronRight size={14} />
                        </ActionButton>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p>
                  {total
                    ? '该筛选下没有图片。'
                    : result.excluded
                      ? '已确认的图片都在本次验证范围外，或冻结标注已有变化。'
                      : '暂无标注无误的样本。在来源验证的问题复核中确认标注后，即可在这里比较。'}
                </p>
              )}
              {result.excluded && total ? (
                <p>
                  {' 另有 '}
                  {result.excluded}
                  {' 张已确认图片因验证范围或标注变化未纳入。 '}
                </p>
              ) : null}
              {result.images.total > 12 ? (
                <PagePagination
                  page={page}
                  total={result.images.total}
                  pageSize={pageSize}
                  busy={busy}
                  onChange={(event) => {
                    bindings.page.value = event
                  }}
                  onSizeChange={(size) => {
                    bindings.pageSize.value = size
                    bindings.page.value = 1
                  }}
                />
              ) : null}
              <footer>
                <span>{'复核来源'}</span>
                {(result.sources ?? []).map((source) => (
                  <RouteLink
                    key={source.id}
                    to={{
                      path: `/projects/${projectId}/validation`,
                      query: { view: 'reviews', run: source.id, status: 'confirmed' },
                    }}
                    onClick={() => {
                      props.onClose?.()
                    }}
                  >
                    {source.name}
                  </RouteLink>
                ))}
              </footer>
            </>
          ) : null}
        </section>
        {opened && result ? (
          <ComparisonImageDialog
            projectId={projectId}
            comparison={comparison}
            imageId={opened}
            previous={index > 0}
            next={index >= 0 && index + 1 < result.images.items.length}
            onClose={() => {
              bindings.opened.value = ''
            }}
            onNavigate={(event) => {
              bindings.opened.value = result.images.items[index + event]?.image_id ?? opened
            }}
          />
        ) : null}
      </>
    )
  }
})
