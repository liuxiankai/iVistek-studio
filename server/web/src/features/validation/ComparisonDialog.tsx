import { Disclosure } from '../../components/Disclosure'
import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex, Typography, Button } from 'antd'
import AppDialog from '../../components/AppDialog'
import PagePagination from '../../components/PagePagination'
import { ActionButton, AlertBox, DataTable, SelectInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, afterPaint, derive, onDispose, state, view } from '../../lib/viewModel'
import { categoryLabel, imageUrl, type Page, projectPath } from '../projects/api'
import type { TrainingOptions } from '../training/api'
import ComparisonImageDialog from './ComparisonImageDialog'
import NewIssueReviews from './NewIssueReviews'
import ReviewedComparisonPanel from './ReviewedComparisonPanel'
import { type Comparison, type Metrics, percent, type ValidationRun } from './api'
type ErrorCount = 'fp' | 'fn'
type Scope = 'all' | 'reviewed' | 'new_issues'
type Props = { projectId: string; run: ValidationRun; editable: boolean } & {
  onClose?: (...args: []) => void
  onPrepare?: (...args: [reference?: ValidationRun]) => void
}
export default view<Props>((props) => {
  const candidates = state<(ValidationRun & { reason: string })[]>([]),
    candidatePage = state(0),
    candidateTotal = state(0),
    baseline = state<string | null>(null)
  const result = state<Comparison | null>(null),
    loading = state(false),
    candidatesLoading = state(false),
    error = state(''),
    kind = state('all'),
    page = state(1),
    pageSize = state(24),
    openedImage = state('')
  const drill = state<{
    id: string
    label: string
    metric: ErrorCount
    direction: 'more' | 'less'
  } | null>(null)
  const samples = state<HTMLElement>()
  const scope = state<Scope>('all')
  function selectScope(value: Scope) {
    if (scope.value === value) return
    const reload = scope.value === 'new_issues' || value === 'new_issues'
    scope.value = value
    if (reload) filterChanged()
  }
  const showAllClasses = state(false)
  const classRows = derive(() => {
    if (!result.value) return []
    const base = new Map(result.value.baseline.report.categories.map((item) => [item.id, item]))
    return result.value.candidate.report.categories
      .flatMap((item) => {
        const old = base.get(item.id)
        return old ? [{ item, old, fp: item.fp - old.fp, fn: item.fn - old.fn }] : []
      })
      .sort(
        (a, b) =>
          Math.max(0, b.fp, b.fn) - Math.max(0, a.fp, a.fn) ||
          Math.abs(b.fp) + Math.abs(b.fn) - Math.abs(a.fp) - Math.abs(a.fn) ||
          a.item.name.localeCompare(b.item.name),
      )
  })
  const changedClasses = derive(() => classRows.value.filter((row) => row.fp || row.fn))
  const errorCounts = ['fp', 'fn'] as const
  const drillLabel = derive(() =>
    drill.value
      ? drill.value.label +
        ' · ' +
        (drill.value.metric === 'fp' ? '误检' : '漏检') +
        (drill.value.direction === 'more' ? '增加' : '减少')
      : '',
  )
  async function showSamples(id: string, label: string, metric: ErrorCount, difference: number) {
    drill.value = { id, label, metric, direction: difference > 0 ? 'more' : 'less' }
    kind.value = 'all'
    page.value = 1
    await compare()
    await afterPaint()
    samples.value?.scrollIntoView({ block: 'start' })
  }
  function resetSamples() {
    drill.value = null
    filterChanged()
  }
  function changeBaseline() {
    showAllClasses.value = false
    kind.value = 'all'
    resetSamples()
  }
  const reference = derive(() => candidates.value.find((item) => item.id === baseline.value))
  const controller = new AbortController()
  let sequence = 0
  const index = derive(
    () => result.value?.images.items.findIndex((item) => item.image_id === openedImage.value) ?? -1,
  )
  const parameters: { key: keyof TrainingOptions; label: string }[] = [
    { key: 'preset', label: '预训练模型（空值表示项目模型微调）' },
    { key: 'base_model_id', label: '微调来源模型' },
    { key: 'dataset_id', label: '训练数据集版本' },
    { key: 'epochs', label: '计划轮数' },
    { key: 'image_size', label: '训练输入尺寸' },
    { key: 'batch', label: '批大小' },
    { key: 'seed', label: '随机种子' },
    { key: 'device', label: '请求设备' },
    { key: 'amp', label: '请求混合精度' },
  ]
  const metrics: { key: keyof Metrics; name: string; ratio: boolean }[] = [
    { key: 'precision', name: '精确率', ratio: true },
    { key: 'recall', name: '召回率', ratio: true },
    { key: 'f1', name: 'F1', ratio: true },
    { key: 'fp', name: '误检目标', ratio: false },
    { key: 'fn', name: '漏检目标', ratio: false },
  ]
  function delta(current: number | null, previous: number | null, ratio = false) {
    if (current === null || previous === null) return '—'
    const diff = (current - previous) * (ratio ? 100 : 1)
    return `${diff > 0 ? '+' : ''}${ratio ? diff.toFixed(1) : diff}${ratio ? ' 个百分点' : ''}`
  }
  async function more() {
    if (candidatesLoading.value) return
    candidatesLoading.value = true
    error.value = ''
    try {
      const value = await request<Page<ValidationRun & { reason: string }>>(
        `${projectPath(props.projectId)}/validations/${props.run.id}/comparison-candidates?page=${candidatePage.value + 1}`,
        { signal: controller.signal },
      )
      candidates.value = [
        ...new Map([...candidates.value, ...value.items].map((item) => [item.id, item])).values(),
      ]
      candidateTotal.value = value.total
      candidatePage.value++
      if (!baseline.value) {
        baseline.value = candidates.value.find((item) => !item.reason)?.id ?? null
        if (baseline.value) await compare()
      }
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      candidatesLoading.value = false
    }
  }
  async function compare() {
    const current = ++sequence
    if (!baseline.value || reference.value?.reason) {
      result.value = null
      error.value = ''
      loading.value = false
      return
    }
    loading.value = true
    error.value = ''
    if (result.value?.baseline.id !== baseline.value) result.value = null
    try {
      const query = new URLSearchParams({
        baseline: baseline.value,
        page: String(page.value),
        page_size: String(pageSize.value),
        kind: scope.value === 'new_issues' ? 'new_issues' : kind.value,
      })
      if (drill.value && scope.value !== 'new_issues') {
        query.set('category', drill.value.id)
        query.set('change', drill.value.metric + '_' + drill.value.direction)
      }
      const value = await request<Comparison>(
        `${projectPath(props.projectId)}/validations/${props.run.id}/comparison?${query}`,
        { signal: controller.signal },
      )
      if (current === sequence) result.value = value
    } catch (cause) {
      if (current === sequence && !controller.signal.aborted) error.value = message(cause)
    } finally {
      if (current === sequence) loading.value = false
    }
  }
  async function navigate(offset: number) {
    if (!result.value) return
    const next = result.value.images.items[index.value + offset]
    if (next) openedImage.value = next.image_id
  }
  function filterChanged() {
    page.value = 1
    openedImage.value = ''
    void compare()
  }
  function changePage(value: number) {
    page.value = value
    void compare()
  }
  afterMount(more)
  onDispose(() => {
    controller.abort()
    ++sequence
  })
  const bindings = {
    baseline,
    candidates,
    candidatesLoading,
    candidatePage,
    candidateTotal,
    reference,
    error,
    loading,
    result,
    scope,
    classRows,
    changedClasses,
    showAllClasses,
    samples,
    drill,
    drillLabel,
    kind,
    openedImage,
    page,
    pageSize,
    index,
  }
  return () => {
    const baseline = bindings.baseline.value
    const candidates = bindings.candidates.value
    const candidatesLoading = bindings.candidatesLoading.value
    const candidatePage = bindings.candidatePage.value
    const candidateTotal = bindings.candidateTotal.value
    const reference = bindings.reference.value
    const error = bindings.error.value
    const loading = bindings.loading.value
    const result = bindings.result.value
    const scope = bindings.scope.value

    const classRows = bindings.classRows.value
    const changedClasses = bindings.changedClasses.value
    const showAllClasses = bindings.showAllClasses.value

    const drill = bindings.drill.value
    const drillLabel = bindings.drillLabel.value
    const kind = bindings.kind.value
    const openedImage = bindings.openedImage.value

    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const index = bindings.index.value
    const { run, editable, projectId } = props
    return (
      <>
        <AppDialog
          title="模型版本对比"
          wide
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <div>
              <Flex component="label" vertical gap={4}>
                <span>{'基准模型 · 验证记录'}</span>
                <SelectInput
                  value={baseline}
                  onUpdateValue={(value) => {
                    bindings.baseline.value = value
                    changeBaseline()
                  }}
                  aria-label="基准验证记录"
                  options={candidates.map((item) => ({
                    value: item.id,
                    label: `${item.name} · ${item.context.model_name}${item.reason ? `（${item.reason}）` : ''}`,
                    disabled:
                      item.model_id === run.model_id ||
                      item.state !== 'succeeded' ||
                      item.completed !== item.total,
                  }))}
                  loading={candidatesLoading}
                  placeholder="选择可比较的验证记录"
                />
              </Flex>
              <div>
                <span>{'当前模型 · 验证记录'}</span>
                <strong>{run.context.model_name}</strong>
                <Typography.Text type="secondary">{run.name}</Typography.Text>
              </div>
            </div>
            <Flex align="center" justify="space-between" wrap gap="middle">
              <p>
                {run.context.dataset_name}
                {' · '}
                {run.options.split === 'val' ? '验证集' : '测试集'}
                {' · 置信度 '}
                {run.options.confidence}
                {' · 匹配 IoU '}
                {run.options.match_iou}
                {' · 输入 '}
                {run.options.image_size}
                {' px '}
              </p>
              <ActionButton
                size="small"
                disabled={!editable}
                onClick={() => {
                  props.onPrepare?.()
                }}
              >
                {'同条件验证其他模型'}
              </ActionButton>
            </Flex>
            {candidatePage * 20 < candidateTotal ? (
              <ActionButton size="small" loading={candidatesLoading} onClick={more}>
                {'加载更多验证记录'}
              </ActionButton>
            ) : null}
            {!reference?.reason &&
            !candidatesLoading &&
            !candidates.some((item) => !item.reason) ? (
              <p>{' 当前列表暂无满足条件的基准。可加载更多记录，或按当前条件验证另一个模型。 '}</p>
            ) : null}
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
                <ActionButton
                  size="tiny"
                  onClick={() => {
                    if (baseline) void compare()
                    else void more()
                  }}
                >
                  {'重试加载'}
                </ActionButton>
              </AlertBox>
            ) : null}
            {reference?.reason ? (
              <AlertBox type="warning" showIcon={false}>
                {reference.reason}
                {editable ? (
                  <ActionButton
                    size="small"
                    onClick={() => {
                      props.onPrepare?.(reference)
                    }}
                  >
                    {'按基准条件验证当前模型'}
                  </ActionButton>
                ) : null}
              </AlertBox>
            ) : null}
            {loading ? <p>{'正在比较验证结果…'}</p> : null}
            {result ? (
              <>
                {result.warnings.length ? (
                  <Disclosure
                    label={
                      <>
                        {'评估提示（'}
                        {result.warnings.length}
                        {'）'}
                      </>
                    }
                  >
                    {(result.warnings ?? []).map((warning) => (
                      <AlertBox key={warning} type="warning" showIcon={false}>
                        {warning}
                      </AlertBox>
                    ))}
                  </Disclosure>
                ) : null}
                <nav aria-label="模型对比范围">
                  <Button
                    htmlType="button"
                    aria-pressed={scope === 'all'}
                    onClick={() => {
                      selectScope('all')
                    }}
                  >
                    {' 整体验证 '}
                  </Button>
                  <Button
                    htmlType="button"
                    aria-pressed={scope === 'reviewed'}
                    onClick={() => {
                      selectScope('reviewed')
                    }}
                  >
                    {' 标注无误样本 '}
                  </Button>
                  <Button
                    htmlType="button"
                    aria-pressed={scope === 'new_issues'}
                    onClick={() => {
                      selectScope('new_issues')
                    }}
                  >
                    {' 新增问题图片 '}
                    {result.changes.new_issues !== undefined ? (
                      <span>{result.changes.new_issues}</span>
                    ) : null}
                  </Button>
                </nav>
                {scope === 'reviewed' ? (
                  <ReviewedComparisonPanel
                    key={result.baseline.id}
                    projectId={projectId}
                    comparison={result}
                    onClose={() => {
                      props.onClose?.()
                    }}
                  />
                ) : !loading && !error ? (
                  <>
                    {scope === 'all' ? (
                      <div>
                        {(metrics ?? []).map((metric) => (
                          <div key={metric.key}>
                            <span>{metric.name}</span>
                            <strong>
                              {metric.ratio
                                ? percent(result.candidate.report[metric.key])
                                : result.candidate.report[metric.key]}
                            </strong>
                            <Typography.Text type="secondary">
                              {'基准 '}
                              {metric.ratio
                                ? percent(result.baseline.report[metric.key])
                                : result.baseline.report[metric.key]}
                              {' · '}
                              {delta(
                                result.candidate.report[metric.key],
                                result.baseline.report[metric.key],
                                metric.ratio,
                              )}
                            </Typography.Text>
                          </div>
                        ))}
                      </div>
                    ) : null}
                    {scope === 'all' ? (
                      <section aria-label="各类别变化">
                        <Flex align="center" justify="space-between" wrap gap="middle">
                          <Typography.Title level={5} style={{ marginBlock: 0 }}>
                            {'各类别变化'}
                          </Typography.Title>
                          {changedClasses.length < classRows.length ? (
                            <ActionButton
                              size="small"
                              text
                              onClick={() => {
                                bindings.showAllClasses.value = !showAllClasses
                              }}
                            >
                              {showAllClasses
                                ? '只看有变化的类别'
                                : '查看全部类别（' + classRows.length + '）'}
                            </ActionButton>
                          ) : null}
                        </Flex>
                        {!changedClasses.length ? <p>{'各类别误检和漏检总数均无差异。'}</p> : null}
                        {showAllClasses || changedClasses.length ? (
                          <DataTable size="small">
                            <thead>
                              <tr>
                                <th>{'类别'}</th>
                                <th>{'精确率变化'}</th>
                                <th>{'召回率变化'}</th>
                                <th>{'误检变化'}</th>
                                <th>{'漏检变化'}</th>
                              </tr>
                            </thead>
                            <tbody>
                              {(showAllClasses ? classRows : changedClasses).map((row) => (
                                <tr key={row.item.id}>
                                  <td>{categoryLabel(row.item)}</td>
                                  <td>{delta(row.item.precision, row.old.precision, true)}</td>
                                  <td>{delta(row.item.recall, row.old.recall, true)}</td>
                                  {(errorCounts ?? []).map((key) => (
                                    <td key={key}>
                                      {row[key] ? (
                                        <Button
                                          aria-label={
                                            categoryLabel(row.item) +
                                            ' ' +
                                            (key === 'fp' ? '误检' : '漏检') +
                                            (row[key] > 0 ? '增加' : '减少') +
                                            '，查看图片'
                                          }
                                          onClick={() => {
                                            showSamples(
                                              row.item.id,
                                              categoryLabel(row.item),
                                              key,
                                              row[key],
                                            )
                                          }}
                                        >
                                          {delta(row.item[key], row.old[key])}
                                          {' ↗'}
                                        </Button>
                                      ) : (
                                        <span>{'0'}</span>
                                      )}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </DataTable>
                        ) : null}
                      </section>
                    ) : null}
                    {scope === 'new_issues' ? (
                      <NewIssueReviews
                        key={result.baseline.id}
                        projectId={projectId}
                        runId={run.id}
                        baselineId={result.baseline.id}
                        total={result.images.total}
                        editable={editable}
                        onClose={() => {
                          props.onClose?.()
                        }}
                      />
                    ) : (
                      <Flex
                        align="center"
                        justify="space-between"
                        wrap
                        gap="middle"
                        ref={bindings.samples.bind}
                      >
                        <div>
                          <Typography.Title level={5} style={{ marginBlock: 0 }}>
                            {' 同图检查 '}
                            {drill ? (
                              <span>
                                {' · '}
                                {drillLabel}
                                {'（'}
                                {result.images.total}
                                {' 张）'}
                              </span>
                            ) : null}
                          </Typography.Title>
                          {!drill ? (
                            <p>
                              {' 误检漏检均未增加且有改善 '}
                              {result.changes.fewer}
                              {' 张 · 均未减少且有退步 '}
                              {result.changes.more}
                              {' 张 · 数量均持平 '}
                              {result.changes.equal}
                              {' 张 · 有增有减 '}
                              {result.changes.tradeoff ?? 0}
                              {' 张。有增有减需按实际检测要求判断，数量持平不代表检测内容相同。 '}
                            </p>
                          ) : null}
                        </div>
                        {drill ? (
                          <ActionButton size="small" onClick={resetSamples}>
                            {'清除类别筛选'}
                          </ActionButton>
                        ) : (
                          <SelectInput
                            value={kind}
                            onUpdateValue={(value) => {
                              bindings.kind.value = value
                              filterChanged()
                            }}
                            aria-label="对比图片筛选"
                            options={[
                              { value: 'all', label: '全部图片' },
                              { value: 'more', label: '有退步且无改善' },
                              { value: 'fewer', label: '有改善且无退步' },
                              { value: 'equal', label: '误检漏检数量均持平' },
                              { value: 'tradeoff', label: '误检漏检有增有减' },
                            ]}
                          />
                        )}
                      </Flex>
                    )}
                    <BusinessGrid>
                      {(result.images.items ?? []).map((item) => (
                        <Button
                          style={{
                            width: '100%',
                            height: 'auto',
                            whiteSpace: 'normal',
                            display: 'flex',
                            flexDirection: 'column',
                            alignItems: 'stretch',
                            textAlign: 'start',
                            padding: 8,
                            overflow: 'hidden',
                          }}
                          key={item.image_id}
                          htmlType="button"
                          aria-label={`对比 ${item.filename}`}
                          onClick={() => {
                            bindings.openedImage.value = item.image_id
                          }}
                        >
                          <img
                            style={{
                              display: 'block',
                              width: '100%',
                              height: 128,
                              objectFit: 'contain',
                            }}
                            src={imageUrl(projectId, item.image_id, 'thumbnail')}
                            alt=""
                            loading="lazy"
                          />
                          <strong>{item.filename}</strong>
                          <span>
                            {'基准：误检 '}
                            {item.baseline.fp}
                            {' · 漏检 '}
                            {item.baseline.fn}
                          </span>
                          <span>
                            {'当前：误检 '}
                            {item.candidate.fp}
                            {' · 漏检 '}
                            {item.candidate.fn}
                          </span>
                        </Button>
                      ))}
                    </BusinessGrid>
                    {!result.images.total ? (
                      <p>
                        {scope === 'new_issues'
                          ? '本次对比没有新增问题图片。'
                          : '当前条件下没有图片。'}
                      </p>
                    ) : null}
                    {scope !== 'new_issues' || result.images.total > 12 ? (
                      <PagePagination
                        page={page}
                        total={result.images.total}
                        pageSize={pageSize}
                        busy={loading}
                        onChange={changePage}
                        onSizeChange={(event) => {
                          bindings.pageSize.value = event
                          changePage(1)
                        }}
                      />
                    ) : null}
                    {scope === 'all' && result.experiments ? (
                      <Disclosure label={<>{'训练参数差异（评估使用上方固定条件）'}</>}>
                        <DataTable size="small">
                          <thead>
                            <tr>
                              <th>{'参数'}</th>
                              <th>{'基准模型训练'}</th>
                              <th>{'当前模型训练'}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(parameters ?? []).map((parameter) => (
                              <tr key={parameter.key}>
                                <td>{parameter.label}</td>
                                <td>
                                  {result.experiments!.baseline?.options[parameter.key] ?? '未记录'}
                                </td>
                                <td>
                                  {result.experiments!.candidate?.options[parameter.key] ??
                                    '未记录'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </DataTable>
                      </Disclosure>
                    ) : null}
                  </>
                ) : null}
              </>
            ) : null}
          </Flex>
        </AppDialog>
        {openedImage && result ? (
          <ComparisonImageDialog
            projectId={projectId}
            comparison={result}
            imageId={openedImage}
            categoryId={scope === 'all' ? drill?.id : undefined}
            categoryLabel={scope === 'all' ? drillLabel : '新增问题图片'}
            previous={index > 0}
            next={index >= 0 && index + 1 < result.images.items.length}
            onClose={() => {
              bindings.openedImage.value = ''
            }}
            onNavigate={navigate}
          />
        ) : null}
      </>
    )
  }
})
