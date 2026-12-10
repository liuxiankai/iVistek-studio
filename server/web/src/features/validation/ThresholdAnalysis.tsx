import { Disclosure } from '../../components/Disclosure'
import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex, Typography, Button } from 'antd'
import { ChartNoAxesCombined, Play, RefreshCw, SlidersHorizontal } from 'lucide-react'
import { Fragment } from 'react'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  DataTable,
  NumberInput,
  SelectInput,
} from '../../components/controls'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { imageUrl, projectPath } from '../projects/api'
import { type Comparison, finished, percent, type ValidationRun, validationStates } from './api'
import ComparisonImageDialog from './ComparisonImageDialog'
type ThresholdRun = ValidationRun & { reason: string }
interface Analysis {
  source: ValidationRun
  reference: ValidationRun
  items: ThresholdRun[]
  total: number
  truncated: boolean
}
type Props = { projectId: string; run: ValidationRun; editable: boolean } & {
  onClose?: (...args: []) => void
}
export default view<Props>((props) => {
  const data = state<Analysis | null>(null),
    error = state(''),
    actionError = state(''),
    busy = state(false),
    loading = state(false)
  const confidence = state<number | null>(0.4),
    sweepId = state(crypto.randomUUID()),
    singleId = state(crypto.randomUUID())
  const candidate = state(''),
    comparison = state<Comparison | null>(null),
    comparisonError = state(''),
    comparing = state(false)
  const kind = state('changed'),
    page = state(1),
    pageSize = state(24),
    imageId = state('')
  const imageIndex = derive(
    () => comparison.value?.images.items.findIndex((item) => item.image_id === imageId.value) ?? -1,
  )
  function navigate(offset: number) {
    const item = comparison.value?.images.items[imageIndex.value + offset]
    if (item) imageId.value = item.image_id
  }
  const cancelling = state('')
  const base = `${projectPath(props.projectId)}/validations/${props.run.id}`
  const controller = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined,
    sequence = 0
  const root = derive(() => data.value?.source ?? props.run)
  const points = derive(() =>
    [...new Set([0.1, 0.25, 0.4, 0.6, root.value.options.confidence])].sort((a, b) => a - b),
  )
  const curve = derive(() => {
    const eligible = (data.value?.items ?? []).filter(
      (run) => !run.reason && run.state === 'succeeded',
    )
    const reference = data.value?.reference
    if (reference?.context.runtime && Object.keys(reference.context.runtime).length)
      eligible.push({ ...reference, reason: '' })
    const byConfidence = new Map<number, ThresholdRun>()
    for (const run of eligible)
      if (!byConfidence.has(run.options.confidence)) byConfidence.set(run.options.confidence, run)
    return [...byConfidence.values()].sort((a, b) => a.options.confidence - b.options.confidence)
  })
  const series = [
    { key: 'precision', label: '精确率', color: '#2563eb' },
    { key: 'recall', label: '召回率', color: '#d97706' },
    { key: 'f1', label: 'F1', color: '#7c3aed' },
  ] as const
  function path(key: 'precision' | 'recall' | 'f1') {
    let valid = false
    return curve.value
      .map((run) => {
        const value = run.report[key]
        if (value === null) {
          valid = false
          return ''
        }
        const point = `${valid ? 'L' : 'M'}${50 + run.options.confidence * 690},${190 - value * 165}`
        valid = true
        return point
      })
      .join(' ')
  }
  observe(confidence, () => {
    singleId.value = crypto.randomUUID()
  })
  async function load() {
    if (loading.value) return
    loading.value = true
    try {
      data.value = await request<Analysis>(`${base}/thresholds`, { signal: controller.signal })
      error.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  async function create(sweep: boolean) {
    if (busy.value || (!sweep && confidence.value === null)) return
    busy.value = true
    actionError.value = ''
    try {
      await request(`${base}/${sweep ? 'threshold-sweep' : 'thresholds'}`, {
        method: 'POST',
        body: JSON.stringify(
          sweep
            ? { request_id: sweepId.value }
            : { request_id: singleId.value, confidence: confidence.value },
        ),
        signal: controller.signal,
      })
      if (sweep) sweepId.value = crypto.randomUUID()
      else singleId.value = crypto.randomUUID()
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) actionError.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  async function cancel(run: ValidationRun) {
    if (cancelling.value) return
    cancelling.value = run.id
    try {
      await request(`${projectPath(props.projectId)}/validations/${run.id}/cancel`, {
        method: 'POST',
        signal: controller.signal,
      })
      await load()
    } catch (cause) {
      if (!controller.signal.aborted) actionError.value = message(cause)
    } finally {
      cancelling.value = ''
    }
  }
  async function compare(id = candidate.value) {
    const reference = data.value?.reference
    if (!reference || id === reference.id) return
    candidate.value = id
    imageId.value = ''
    comparison.value = null
    const current = ++sequence
    comparing.value = true
    try {
      const query = new URLSearchParams({
        candidate: id,
        baseline: reference.id,
        kind: kind.value,
        page: String(page.value),
        page_size: String(pageSize.value),
      })
      const result = await request<Comparison>(`${base}/threshold-comparison?${query}`, {
        signal: controller.signal,
      })
      if (current === sequence) {
        comparison.value = result
        comparisonError.value = ''
      }
    } catch (cause) {
      if (current === sequence && !controller.signal.aborted) comparisonError.value = message(cause)
    } finally {
      if (current === sequence) comparing.value = false
    }
  }
  function select(run: ValidationRun) {
    page.value = 1
    void compare(run.id)
  }
  function resize(size: number) {
    pageSize.value = size
    changePage(1)
  }
  function changePage(value: number) {
    page.value = value
    void compare()
  }
  function filter() {
    page.value = 1
    void compare()
  }
  function schedule() {
    timer = setTimeout(async () => {
      if (!document.hidden) await load()
      if (!controller.signal.aborted) schedule()
    }, 4000)
  }
  function delta(value: number) {
    return `${value > 0 ? '+' : ''}${value}`
  }
  afterMount(async () => {
    await load()
    schedule()
  })
  onDispose(() => {
    controller.abort()
    clearTimeout(timer)
    ++sequence
  })
  const bindings = {
    busy,
    root,
    loading,
    confidence,
    points,
    error,
    actionError,
    data,
    curve,
    candidate,
    cancelling,
    comparisonError,
    comparing,
    comparison,
    kind,
    imageId,
    page,
    pageSize,
    imageIndex,
  }
  return () => {
    const busy = bindings.busy.value
    const root = bindings.root.value
    const loading = bindings.loading.value
    const confidence = bindings.confidence.value
    const points = bindings.points.value
    const error = bindings.error.value
    const actionError = bindings.actionError.value
    const data = bindings.data.value
    const curve = bindings.curve.value

    const cancelling = bindings.cancelling.value
    const comparisonError = bindings.comparisonError.value
    const comparing = bindings.comparing.value
    const comparison = bindings.comparison.value
    const kind = bindings.kind.value
    const imageId = bindings.imageId.value

    const page = bindings.page.value
    const pageSize = bindings.pageSize.value
    const imageIndex = bindings.imageIndex.value
    const { editable, projectId } = props
    return (
      <>
        <AppDialog
          title="阈值分析"
          wide
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <header>
              <div>
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  {root.context.model_name}
                </Typography.Title>
                <p>
                  {root.context.dataset_name}
                  <span>{root.options.split === 'val' ? '验证集' : '测试集'}</span>
                </p>
              </div>
              <ActionButton quaternary loading={loading} onClick={load}>
                <RefreshCw size={15} />
                {'刷新结果'}
              </ActionButton>
            </header>
            {root.options.split === 'test' ? (
              <AlertBox type="warning" showIcon={false}>
                {
                  '在测试集上反复选择阈值会影响独立验收。建议日常调参使用验证集，选定方案后再用独立测试集验收。'
                }
              </AlertBox>
            ) : null}
            <BusinessGrid>
              <aside>
                <Typography.Title level={5} style={{ marginBlock: 0 }}>
                  <SlidersHorizontal size={16} />
                  {'分析设置'}
                </Typography.Title>
                <dl>
                  <div>
                    <dt>{'对照阈值'}</dt>
                    <dd>{root.options.confidence}</dd>
                  </div>
                  <div>
                    <dt>{'输入尺寸'}</dt>
                    <dd>{root.options.image_size}</dd>
                  </div>
                  <div>
                    <dt>{'匹配 IoU'}</dt>
                    <dd>{root.options.match_iou}</dd>
                  </div>
                </dl>
                <div>
                  <h5>{'常用阈值'}</h5>
                  <div>
                    {(points ?? []).map((point) => (
                      <span key={point}>{point}</span>
                    ))}
                  </div>
                  <ActionButton
                    type="primary"
                    block
                    disabled={!editable || busy}
                    loading={busy}
                    onClick={() => {
                      create(true)
                    }}
                  >
                    {'运行常用阈值（'}
                    {points.length}
                    {' 次）'}
                  </ActionButton>
                  <p>{'每个阈值独立重新推理，可逐项取消。'}</p>
                </div>
                <div>
                  <label htmlFor="threshold-confidence">{'自定义阈值'}</label>
                  <div>
                    <NumberInput
                      value={confidence}
                      onUpdateValue={(value) => {
                        bindings.confidence.value = value
                      }}
                      inputProps={{ id: 'threshold-confidence' }}
                      aria-label="分析置信度"
                      min={0.001}
                      max={1}
                      step={0.05}
                      precision={3}
                      disabled={busy}
                    />
                    <ActionButton
                      disabled={!editable || busy || confidence === null}
                      aria-label="添加单个阈值验证"
                      onClick={() => {
                        create(false)
                      }}
                    >
                      <Play size={14} />
                      {'运行'}
                    </ActionButton>
                  </div>
                </div>
                {!Object.keys(root.context.runtime ?? {}).length ? (
                  <p>{' 旧报告缺少运行口径。运行常用阈值会同时重测原阈值，建立对照。 '}</p>
                ) : null}
                <Disclosure label={<> {'如何判断结果'} </>}>
                  <p>
                    {'先比较漏检与误检，再打开图片确认变化。最高 F1 不一定符合关键类别的检测要求。'}
                  </p>
                  <p>
                    {
                      ' 连线只连接已完成且口径一致的测量点。相同阈值采用最近完成的结果，全部任务保留在列表中。 '
                    }
                  </p>
                </Disclosure>
              </aside>
              <section aria-label="分析结果">
                {error ? (
                  <AlertBox type="error" showIcon={false} role="alert">
                    {error}
                    {'。结果加载失败，请点击“刷新结果”，无需重新提交任务。'}
                  </AlertBox>
                ) : null}
                {actionError ? (
                  <AlertBox type="error" showIcon={false} role="alert">
                    {actionError}
                    {'。操作失败可使用原按钮重试，已创建的任务会保留。'}
                  </AlertBox>
                ) : null}
                {data?.truncated ? (
                  <p>
                    {' 仅展示最近 100 条阈值记录，共 '}
                    {data.total}
                    {' 条；完整报告可在验证列表查看。 '}
                  </p>
                ) : null}
                {curve.some((experiment) => (experiment.context.limited_images ?? 0) > 0) ? (
                  <AlertBox type="warning" showIcon={false}>
                    {
                      '部分阈值达到每图 1000 个预测上限，曲线和数量可能受截断影响，不能据此直接选择阈值。'
                    }
                  </AlertBox>
                ) : null}
                {curve.length ? (
                  <div>
                    <article>
                      <div>
                        <Typography.Title level={5} style={{ marginBlock: 0 }}>
                          {'阈值与验证表现'}
                        </Typography.Title>
                        <div>
                          {(series ?? []).map((line) => (
                            <span key={line.key}>
                              <i style={Object.assign({}, { background: line.color })} />
                              {line.label}
                            </span>
                          ))}
                        </div>
                      </div>
                      <svg viewBox="0 0 780 225" role="img" aria-label="置信度与精确率召回率F1曲线">
                        {[0, 0.5, 1].map((tick) => (
                          <g key={tick}>
                            <line
                              x1="50"
                              x2="740"
                              y1={190 - tick * 165}
                              y2={190 - tick * 165}
                              stroke="var(--ant-color-border)"
                            />
                            <text x="42" y={194 - tick * 165} textAnchor="end">
                              {tick * 100}
                              {'%'}
                            </text>
                            <text x={50 + tick * 690} y="215" textAnchor="middle">
                              {tick}
                            </text>
                          </g>
                        ))}
                        {(series ?? []).map((line) => (
                          <g key={line.key}>
                            <path
                              d={path(line.key)}
                              stroke={line.color}
                              strokeWidth="2"
                              fill="none"
                            />
                            {(curve ?? []).map((experiment) => (
                              <Fragment key={experiment.id}>
                                {experiment.report[line.key] !== null ? (
                                  <circle
                                    cx={50 + experiment.options.confidence * 690}
                                    cy={190 - experiment.report[line.key]! * 165}
                                    r="4"
                                    fill={line.color}
                                  >
                                    <title>
                                      {' 阈值 '}
                                      {experiment.options.confidence}
                                      {'：'}
                                      {line.label}
                                      {percent(experiment.report[line.key])}
                                    </title>
                                  </circle>
                                ) : null}
                              </Fragment>
                            ))}
                          </g>
                        ))}
                      </svg>
                      <p>
                        {curve.length}
                        {' 个已验证阈值 '}
                        <span>{'横轴：置信度阈值'}</span>
                      </p>
                    </article>
                  </div>
                ) : (
                  <div>
                    <div>
                      <ChartNoAxesCombined size={30} strokeWidth={1.5} />
                    </div>
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {data?.items.length ? '等待验证结果' : '从一组阈值开始分析'}
                    </Typography.Title>
                    <p>
                      {data?.items.length
                        ? '任务完成后，自动展示可比较的曲线和结果。'
                        : '运行左侧常用阈值，查看精确率与召回率的取舍。'}
                    </p>
                    <span>{'保留原报告与标注，不修改部署参数'}</span>
                  </div>
                )}
                {data?.items.length ? (
                  <section>
                    <Flex align="center" justify="space-between" wrap gap="middle">
                      <Typography.Title level={5} style={{ marginBlock: 0 }}>
                        {' 验证记录 '}
                        <span>{data.items.length}</span>
                      </Typography.Title>
                      <span>{'选择结果，查看变化图片'}</span>
                    </Flex>
                    <div>
                      <DataTable size="small" singleLine={true}>
                        <thead>
                          <tr>
                            <th>{'阈值'}</th>
                            <th>{'状态 / 进度'}</th>
                            <th>{'精确率'}</th>
                            <th>{'召回率'}</th>
                            <th>{'F1'}</th>
                            <th>{'误检 / 漏检'}</th>
                            <th>{'操作'}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(data.items ?? []).map((experiment) => (
                            <tr key={experiment.id}>
                              <td>
                                {experiment.options.confidence}
                                {experiment.id === data.reference.id ? (
                                  <Typography.Text type="secondary">{'对照'}</Typography.Text>
                                ) : null}
                              </td>
                              <td>
                                {validationStates[experiment.state]}
                                {' · '}
                                {experiment.completed}
                                {'/'}
                                {experiment.total}
                                {experiment.error ? (
                                  <Typography.Text type="secondary">
                                    {experiment.error}
                                  </Typography.Text>
                                ) : null}
                                {experiment.context.limited_images ? (
                                  <Typography.Text type="secondary">
                                    {experiment.context.limited_images}
                                    {' 张达到预测上限'}
                                  </Typography.Text>
                                ) : null}
                              </td>
                              <td>
                                {experiment.state === 'succeeded'
                                  ? percent(experiment.report.precision)
                                  : '—'}
                              </td>
                              <td>
                                {experiment.state === 'succeeded'
                                  ? percent(experiment.report.recall)
                                  : '—'}
                              </td>
                              <td>
                                {experiment.state === 'succeeded'
                                  ? percent(experiment.report.f1)
                                  : '—'}
                              </td>
                              <td>
                                {experiment.state === 'succeeded'
                                  ? `${experiment.report.fp} / ${experiment.report.fn}`
                                  : '—'}
                              </td>
                              <td>
                                {!finished.has(experiment.state) ? (
                                  <ActionButton
                                    size="small"
                                    disabled={!!cancelling || experiment.cancel_requested}
                                    onClick={() => {
                                      cancel(experiment)
                                    }}
                                  >
                                    {experiment.cancel_requested ? '等待取消' : '取消'}
                                  </ActionButton>
                                ) : experiment.id !== data.reference.id ? (
                                  <ActionButton
                                    size="small"
                                    disabled={!!experiment.reason}
                                    onClick={() => {
                                      select(experiment)
                                    }}
                                  >
                                    {'查看变化图片'}
                                  </ActionButton>
                                ) : null}
                                {experiment.reason ? (
                                  <Typography.Text type="secondary">
                                    {experiment.reason}
                                  </Typography.Text>
                                ) : null}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </DataTable>
                    </div>
                  </section>
                ) : (
                  <p>
                    {loading
                      ? '正在加载分析记录…'
                      : error
                        ? '分析记录加载失败，请刷新重试。'
                        : '尚无阈值分析任务。运行后会自动更新进度。'}
                  </p>
                )}
                {comparisonError ? (
                  <AlertBox type="warning" showIcon={false}>
                    {comparisonError}
                  </AlertBox>
                ) : null}
                {comparing ? <p>{'正在核对同图结果…'}</p> : null}
                {comparison ? (
                  <section>
                    <Flex align="center" justify="space-between" wrap gap="middle">
                      <div>
                        <Typography.Title level={5} style={{ marginBlock: 0 }}>
                          {' 阈值 '}
                          {comparison.baseline.options.confidence}
                          {' → '}
                          {comparison.candidate.options.confidence}
                        </Typography.Title>
                        <p>
                          {' 误检 '}
                          {delta(comparison.candidate.report.fp - comparison.baseline.report.fp)}
                          {' · 漏检 '}
                          {delta(comparison.candidate.report.fn - comparison.baseline.report.fn)}
                          {' · 下方按每张图片的数量变化筛选 '}
                        </p>
                      </div>
                      <SelectInput
                        value={kind}
                        onUpdateValue={(value) => {
                          bindings.kind.value = value
                          filter()
                        }}
                        aria-label="阈值变化筛选"
                        options={[
                          { value: 'changed', label: '误检漏检数量有变化' },
                          { value: 'fp_less', label: '误检减少的图片' },
                          { value: 'fn_more', label: '漏检增加的图片' },
                          { value: 'all', label: '全部图片' },
                        ]}
                        style={Object.assign({}, { width: '220px' })}
                      />
                    </Flex>
                    {(comparison.warnings ?? []).map((warning) => (
                      <AlertBox key={warning} type="warning" showIcon={false}>
                        {warning}
                      </AlertBox>
                    ))}
                    <BusinessGrid columns={3}>
                      {(comparison.images.items ?? []).map((item) => (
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
                          aria-label={`查看阈值变化 ${item.filename}`}
                          onClick={() => {
                            bindings.imageId.value = item.image_id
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
                            {'误检 '}
                            {item.baseline.fp}
                            {' → '}
                            {item.candidate.fp}
                          </span>
                          <span>
                            {'漏检 '}
                            {item.baseline.fn}
                            {' → '}
                            {item.candidate.fn}
                          </span>
                        </Button>
                      ))}
                    </BusinessGrid>
                    {!comparison.images.total ? (
                      <p>{' 此条件下没有图片。数量不变不代表预测位置完全相同。 '}</p>
                    ) : null}
                    <PagePagination
                      page={page}
                      pageSize={pageSize}
                      total={comparison.images.total}
                      busy={comparing}
                      onChange={changePage}
                      onSizeChange={resize}
                    />
                  </section>
                ) : null}
              </section>
            </BusinessGrid>
          </Flex>
        </AppDialog>
        {comparison && imageId ? (
          <ComparisonImageDialog
            projectId={projectId}
            comparison={comparison}
            imageId={imageId}
            previous={imageIndex > 0}
            next={imageIndex >= 0 && imageIndex + 1 < comparison.images.items.length}
            thresholdMode
            onNavigate={navigate}
            onClose={() => {
              bindings.imageId.value = ''
            }}
          />
        ) : null}
      </>
    )
  }
})
