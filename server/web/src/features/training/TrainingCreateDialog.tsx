import { Disclosure } from '../../components/Disclosure'
import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex, Typography, Button } from 'antd'
import { Check, Database, SlidersHorizontal } from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  CheckInput,
  NumberInput,
  SelectInput,
  SwitchInput,
  TextInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, derive, entries, observe, onDispose, state, view } from '../../lib/viewModel'
import { type DatasetVersion, splitLabels } from '../datasets/api'
import { type Page, projectPath } from '../projects/api'
import type { ValidationRun } from '../validation/api'
import type { ModelVersion, TrainingEnvironment, TrainingOptions, TrainingTask } from './api'
type Props = { projectId: string; datasetId?: string; retry?: TrainingTask | null } & {
  onClose?: (...args: []) => void
  onCreated?: (...args: [value: TrainingTask]) => void
}
export default view<Props>((props) => {
  const form = state<TrainingOptions>(
    props.retry
      ? {
          ...props.retry.options,
          dataset_id: props.retry.dataset_id,
          base_model_id: props.retry.base_model_id,
          workers: props.retry.options.workers ?? 2,
          amp: props.retry.options.amp ?? true,
          image_cache: props.retry.options.image_cache ?? 'auto',
          name: `${props.retry.name.slice(0, 70)} 重试`,
          request_id: crypto.randomUUID(),
        }
      : {
          request_id: crypto.randomUUID(),
          dataset_id: props.datasetId ?? '',
          name: '',
          base_model_id: null,
          preset: 'yolo26n.pt',
          epochs: 100,
          image_size: 640,
          batch: 8,
          device: 'auto',
          seed: 42,
          workers: 2,
          amp: true,
          image_cache: 'auto',
        },
  )
  const source = state(form.value.base_model_id ?? form.value.preset)
  const versions = state<DatasetVersion[]>([]),
    models = state<ModelVersion[]>([])
  const versionPage = state(0),
    modelPage = state(0),
    versionTotal = state(0),
    modelTotal = state(0)
  const environment = state<TrainingEnvironment | null>(null),
    busy = state(false),
    loading = state(true),
    error = state('')
  const controller = new AbortController()
  const base = projectPath(props.projectId)
  const versionOptions = derive(() =>
    versions.value.map((item) => ({
      value: item.id,
      label: `${item.name} · ${item.report.total} 张图片`,
    })),
  )
  const selectedVersion = derive(() =>
    versions.value.find((item) => item.id === form.value.dataset_id),
  )
  const missingTraining = derive(
    () => selectedVersion.value?.report.categories?.filter((item) => item.train === 0) ?? [],
  )
  const missingValidation = derive(
    () =>
      selectedVersion.value?.report.categories?.filter(
        (item) => item.train > 0 && item.val === 0,
      ) ?? [],
  )
  const sparseTraining = derive(
    () =>
      selectedVersion.value?.report.categories?.filter(
        (item) => item.train > 0 && item.train < 20,
      ) ?? [],
  )
  const missingAcknowledged = state(false)
  observe(
    () => form.value.dataset_id,
    () => {
      missingAcknowledged.value = false
    },
  )
  const presets = [
    { value: 'yolo26n.pt', label: 'YOLO26n', size: '轻量' },
    { value: 'yolo26s.pt', label: 'YOLO26s', size: '小型' },
    { value: 'yolo26m.pt', label: 'YOLO26m', size: '中型' },
  ]
  if (props.retry?.options.preset.startsWith('yolo11'))
    presets.push({
      value: props.retry.options.preset,
      label: props.retry.options.preset.slice(0, -3),
      size: '原任务',
    })
  const referenceId = state<string | null>(null)
  const knownNames = state<Record<string, string>>({})
  const origin = state<ValidationRun | null>(null)
  const originError = state(''),
    originLoading = state(false),
    referenceError = state(''),
    referenceTask = state<TrainingTask | null>(null)
  const reloadReference = state(0)
  const modelOptions = derive(() => {
    const entries = new Map(models.value.map((item) => [item.id, item.name]))
    for (const [id, name] of Object.entries(knownNames.value)) entries.set(id, name)
    return [...entries].map(([value, label]) => ({ value, label }))
  })
  const weightLabel = derive(
    () =>
      presets.find((item) => item.value === source.value)?.label ??
      modelOptions.value.find((item) => item.value === source.value)?.label ??
      '项目模型权重',
  )
  observe(
    () => selectedVersion.value?.source_validation_id,
    async (id, _, cleanup) => {
      const active = new AbortController()
      cleanup(() => active.abort())
      origin.value = null
      originError.value = ''
      originLoading.value = !!id
      referenceId.value = props.retry?.base_model_id ?? null
      if (!id) return
      try {
        const run = await request<ValidationRun>(`${base}/validations/${encodeURIComponent(id)}`, {
          signal: active.signal,
        })
        if (active.signal.aborted) return
        origin.value = run
        knownNames.value[run.model_id] = run.context.model_name
        referenceId.value = run.model_id
      } catch (cause) {
        if (!active.signal.aborted) originError.value = message(cause)
      } finally {
        if (!active.signal.aborted) originLoading.value = false
      }
    },
    { immediate: true },
  )
  observe(
    [referenceId, reloadReference],
    async ([id], _, cleanup) => {
      const active = new AbortController()
      cleanup(() => active.abort())
      referenceTask.value = null
      referenceError.value = ''
      if (!id) return
      try {
        const task = await request<TrainingTask>(`${base}/training/${encodeURIComponent(id)}`, {
          signal: active.signal,
        })
        if (!active.signal.aborted && task.id === id) {
          referenceTask.value = task
          knownNames.value[id] = task.name
        }
      } catch (cause) {
        if (!active.signal.aborted) referenceError.value = message(cause)
      }
    },
    { immediate: true },
  )
  function recipe(options: TrainingOptions) {
    return {
      epochs: options.epochs,
      image_size: options.image_size,
      batch: options.batch,
      device: options.device,
      seed: options.seed,
      workers: options.workers ?? 2,
      amp: options.amp ?? true,
      image_cache: options.image_cache ?? 'auto',
    }
  }
  function copyParameters() {
    if (referenceTask.value) Object.assign(form.value, recipe(referenceTask.value.options))
  }
  const parameterLabels = {
    epochs: '训练轮数',
    image_size: '输入尺寸',
    batch: '每批图片数',
    device: '运行设备',
    seed: '随机种子',
    workers: '数据加载进程',
    amp: '混合精度',
    image_cache: '图片缓存',
  }
  const differences = derive(() => {
    if (!referenceTask.value) return []
    const previous = recipe(referenceTask.value.options),
      current = recipe(form.value)
    return (Object.keys(previous) as (keyof typeof previous)[])
      .filter((key) => previous[key] !== current[key])
      .map((key) => parameterLabels[key])
  })
  const devices = derive(() => [
    { value: 'auto', label: '自动选择（优先 GPU）' },
    { value: 'cpu', label: 'CPU' },
    { value: '0', label: 'GPU 0' },
    ...(!['auto', 'cpu', '0'].includes(form.value.device)
      ? [{ value: form.value.device, label: `GPU ${form.value.device}` }]
      : []),
  ])
  const valid = derive(
    () =>
      form.value.name.trim() &&
      selectedVersion.value &&
      (!missingTraining.value.length || missingAcknowledged.value) &&
      form.value.image_size >= 64 &&
      form.value.image_size % 32 === 0 &&
      form.value.epochs >= 1 &&
      form.value.batch >= 1 &&
      Number.isInteger(form.value.seed) &&
      form.value.seed >= 0 &&
      form.value.seed <= 2147483647 &&
      Number.isInteger(form.value.workers) &&
      (form.value.workers ?? -1) >= 0 &&
      (form.value.workers ?? 9) <= 8,
  )
  observe(
    () => [
      form.value.name,
      form.value.dataset_id,
      source.value,
      form.value.epochs,
      form.value.image_size,
      form.value.batch,
      form.value.device,
      form.value.seed,
      form.value.workers,
      form.value.amp,
      form.value.image_cache,
    ],
    () => {
      form.value.request_id = crypto.randomUUID()
    },
  )
  async function more(kind: 'datasets' | 'models') {
    try {
      if (kind === 'datasets') {
        const result = await request<Page<DatasetVersion>>(
          `${base}/datasets?page=${versionPage.value + 1}`,
          { signal: controller.signal },
        )
        const byId = new Map([...versions.value, ...result.items].map((item) => [item.id, item]))
        versions.value = [...byId.values()]
        versionPage.value++
        versionTotal.value = result.total
      } else {
        const result = await request<Page<ModelVersion>>(
          `${base}/models?page=${modelPage.value + 1}`,
          { signal: controller.signal },
        )
        models.value.push(...result.items)
        modelPage.value++
        modelTotal.value = result.total
      }
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  async function initialize() {
    loading.value = true
    error.value = ''
    versions.value = []
    models.value = []
    versionPage.value = 0
    modelPage.value = 0
    await Promise.all([more('datasets'), more('models')])
    try {
      environment.value = await request<TrainingEnvironment>('/training/environment', {
        signal: controller.signal,
      })
      if (
        form.value.dataset_id &&
        !versions.value.some((item) => item.id === form.value.dataset_id)
      ) {
        versions.value.unshift(
          await request<DatasetVersion>(`${base}/datasets/${form.value.dataset_id}`, {
            signal: controller.signal,
          }),
        )
      }
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  async function submit() {
    if (busy.value || loading.value || !environment.value?.installed || !valid.value) return
    busy.value = true
    error.value = ''
    const preset = source.value.endsWith('.pt') ? source.value : ''
    try {
      const task = await request<TrainingTask>(`${base}/training`, {
        method: 'POST',
        body: JSON.stringify({
          ...form.value,
          preset,
          base_model_id: preset ? null : source.value,
        }),
        signal: controller.signal,
      })
      props.onCreated?.(task)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(initialize)
  onDispose(() => controller.abort())
  const bindings = {
    busy,
    form,
    versionOptions,
    versionPage,
    versionTotal,
    source,
    originLoading,
    originError,
    origin,
    modelOptions,
    referenceId,
    modelPage,
    modelTotal,
    models,
    referenceTask,
    referenceError,
    reloadReference,
    missingTraining,
    missingAcknowledged,
    missingValidation,
    sparseTraining,
    selectedVersion,
    weightLabel,
    differences,
    devices,
    environment,
    error,
    loading,
    valid,
  }
  return () => {
    const busy = bindings.busy.value
    const form = bindings.form.value
    const versionOptions = bindings.versionOptions.value
    const versionPage = bindings.versionPage.value
    const versionTotal = bindings.versionTotal.value
    const source = bindings.source.value
    const originLoading = bindings.originLoading.value
    const originError = bindings.originError.value
    const origin = bindings.origin.value
    const modelOptions = bindings.modelOptions.value
    const referenceId = bindings.referenceId.value
    const modelPage = bindings.modelPage.value
    const modelTotal = bindings.modelTotal.value

    const referenceTask = bindings.referenceTask.value
    const referenceError = bindings.referenceError.value

    const missingTraining = bindings.missingTraining.value
    const missingAcknowledged = bindings.missingAcknowledged.value
    const missingValidation = bindings.missingValidation.value
    const sparseTraining = bindings.sparseTraining.value
    const selectedVersion = bindings.selectedVersion.value

    const weightLabel = bindings.weightLabel.value
    const differences = bindings.differences.value
    const devices = bindings.devices.value
    const environment = bindings.environment.value

    const error = bindings.error.value
    const loading = bindings.loading.value
    const valid = bindings.valid.value
    const { retry } = props
    return (
      <>
        <AppDialog
          wide
          title={retry ? '重新创建训练' : '创建训练任务'}
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <BusinessGrid>
            <section aria-label="训练配置">
              <Flex component="label" vertical gap={4}>
                <span>{'任务名称'}</span>
                <TextInput
                  value={form.name}
                  onUpdateValue={(value) => {
                    form.name = value
                  }}
                  inputProps={{ 'aria-label': '任务名称' }}
                  placeholder="例如：V1 阀体检测基线"
                  maxLength={80}
                  disabled={busy}
                />
              </Flex>
              <Flex component="label" vertical gap={4}>
                <span>{'数据集版本'}</span>
                <SelectInput
                  value={form.dataset_id}
                  onUpdateValue={(value) => {
                    form.dataset_id = value
                  }}
                  aria-label="数据集版本"
                  filterable
                  options={versionOptions}
                  placeholder="选择已固定的数据集"
                  disabled={busy}
                />
              </Flex>
              {versionPage * 20 < versionTotal ? (
                <ActionButton
                  size="tiny"
                  onClick={() => {
                    more('datasets')
                  }}
                >
                  {'加载更多数据集版本'}
                </ActionButton>
              ) : null}
              <section>
                <header>
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'起始权重'}
                  </Typography.Title>
                  <Typography.Text type="secondary">{'目标检测'}</Typography.Text>
                </header>
                <BusinessGrid columns={3} aria-label="预训练权重">
                  {(presets ?? []).map((preset) => (
                    <Button
                      key={preset.value}
                      htmlType="button"
                      aria-pressed={source === preset.value}
                      disabled={busy}
                      onClick={() => {
                        bindings.source.value = preset.value
                      }}
                    >
                      <strong>{preset.label}</strong>
                      <span>{preset.size}</span>
                      {source === preset.value ? <Check size={14} /> : null}
                    </Button>
                  ))}
                </BusinessGrid>
                {originLoading ? <div role="status">{'正在读取复核来源…'}</div> : null}
                {originError ? (
                  <AlertBox type="warning" showIcon={false}>
                    {'来源验证读取失败 · '}
                    {originError}
                  </AlertBox>
                ) : null}
                {modelOptions.length || origin || retry?.base_model_id ? (
                  <div>
                    <Flex component="label" vertical gap={4}>
                      <span>{'参考项目模型'}</span>
                      <SelectInput
                        value={referenceId}
                        onUpdateValue={(value) => {
                          bindings.referenceId.value = value
                        }}
                        aria-label="参考项目模型"
                        options={modelOptions}
                        filterable
                        clearable
                        placeholder="选择已有模型"
                        disabled={busy || originLoading}
                      />
                    </Flex>
                    {modelPage * 20 < modelTotal ? (
                      <ActionButton
                        size="tiny"
                        onClick={() => {
                          more('models')
                        }}
                      >
                        {'加载更多项目模型'}
                      </ActionButton>
                    ) : null}
                    {origin ? (
                      <Typography.Text type="secondary">
                        {'来源验证 · '}
                        {origin.name}
                        {'（'}
                        {origin.context.model_name}
                        {'）'}
                      </Typography.Text>
                    ) : null}
                    {referenceId ? (
                      <div>
                        <ActionButton
                          size="small"
                          disabled={busy || !referenceTask}
                          onClick={copyParameters}
                        >
                          {'沿用训练参数'}
                        </ActionButton>
                        <ActionButton
                          size="small"
                          disabled={busy || source === referenceId}
                          onClick={() => {
                            bindings.source.value = referenceId
                          }}
                        >
                          {source === referenceId ? '已选用该权重' : '使用该权重微调'}
                        </ActionButton>
                      </div>
                    ) : null}
                    {referenceError ? (
                      <AlertBox type="warning" showIcon={false}>
                        {'训练参数读取失败 · '}
                        {referenceError}
                        <ActionButton
                          size="tiny"
                          onClick={() => {
                            bindings.reloadReference.value++
                          }}
                        >
                          {'重试读取参数'}
                        </ActionButton>
                      </AlertBox>
                    ) : null}
                  </div>
                ) : null}
              </section>
              <Disclosure
                label={
                  <>
                    <SlidersHorizontal size={15} />
                    {'训练参数 '}
                    <span>
                      {form.epochs}
                      {' 轮 · '}
                      {form.image_size}
                      {' px · 每批 '}
                      {form.batch}
                      {' 张'}
                    </span>
                  </>
                }
              >
                <BusinessGrid>
                  <Flex component="label" vertical gap={4}>
                    <span>{'训练轮数'}</span>
                    <NumberInput
                      value={form.epochs}
                      onUpdateValue={(value) => {
                        form.epochs = value
                      }}
                      inputProps={{ 'aria-label': '训练轮数' }}
                      min={1}
                      max={1000}
                      precision={0}
                      disabled={busy}
                      updateValueOnInput={false}
                    />
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    <span>{'输入尺寸（32 的倍数）'}</span>
                    <NumberInput
                      value={form.image_size}
                      onUpdateValue={(value) => {
                        form.image_size = value
                      }}
                      inputProps={{ 'aria-label': '输入尺寸' }}
                      min={64}
                      max={1280}
                      step={32}
                      precision={0}
                      disabled={busy}
                      updateValueOnInput={false}
                    />
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    <span>{'每批图片数'}</span>
                    <NumberInput
                      value={form.batch}
                      onUpdateValue={(value) => {
                        form.batch = value
                      }}
                      inputProps={{ 'aria-label': '每批图片数' }}
                      min={1}
                      max={64}
                      precision={0}
                      disabled={busy}
                      updateValueOnInput={false}
                    />
                  </Flex>
                </BusinessGrid>
                <BusinessGrid>
                  <Flex component="label" vertical gap={4}>
                    <span>{'数据加载进程'}</span>
                    <NumberInput
                      value={form.workers}
                      onUpdateValue={(value) => {
                        form.workers = value
                      }}
                      min={0}
                      max={8}
                      precision={0}
                      disabled={busy}
                      updateValueOnInput={false}
                      inputProps={{ 'aria-label': '数据加载进程' }}
                    />
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    <span>{'图片缓存'}</span>
                    <SelectInput
                      value={form.image_cache}
                      onUpdateValue={(value) => {
                        form.image_cache = value
                      }}
                      disabled={busy}
                      aria-label="图片缓存"
                      options={[
                        { value: 'auto', label: '自动（内存充足时启用）' },
                        { value: 'off', label: '关闭' },
                      ]}
                    />
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    <span>{'混合精度'}</span>
                    <SwitchInput
                      value={form.amp}
                      onUpdateValue={(value) => {
                        form.amp = value
                      }}
                      disabled={busy}
                      aria-label="混合精度"
                    />
                  </Flex>
                </BusinessGrid>
                <Flex component="label" vertical gap={4}>
                  <span>{'随机种子'}</span>
                  <NumberInput
                    value={form.seed}
                    onUpdateValue={(value) => {
                      form.seed = value
                    }}
                    min={0}
                    max={2147483647}
                    precision={0}
                    disabled={busy}
                    inputProps={{ 'aria-label': '随机种子' }}
                  />
                </Flex>
              </Disclosure>
              {missingTraining.length ? (
                <AlertBox type="warning" showIcon={false} title="部分类别没有训练样本">
                  <p>{'以下类别无法从本次数据中学习识别，增加训练轮数也不能弥补：'}</p>
                  <ul>
                    {(missingTraining ?? []).map((item) => (
                      <li key={item.id}>
                        {item.name}
                        {item.description ? ` · ${item.description}` : ''}
                      </li>
                    ))}
                  </ul>
                  <p>{'如果这些类别需要检测，请先补标或调整数据划分，再创建新版本。'}</p>
                  <CheckInput
                    checked={missingAcknowledged}
                    onUpdateChecked={(value) => {
                      bindings.missingAcknowledged.value = value
                    }}
                    disabled={busy}
                  >
                    {'本次暂不要求识别这些类别，继续训练'}
                  </CheckInput>
                </AlertBox>
              ) : null}
              {missingValidation.length || sparseTraining.length ? (
                <AlertBox type="info" showIcon={false} title="样本覆盖提醒">
                  {sparseTraining.length ? (
                    <p>
                      {' 训练目标少于 20 个：'}
                      {sparseTraining.map((item) => `${item.name}（${item.train} 个）`).join('、')}
                      {'。这是补样本提示，不是效果合格标准；优先增加不同视频或工件的样本。 '}
                    </p>
                  ) : null}
                  {missingValidation.length ? (
                    <p>
                      {' 验证集未覆盖：'}
                      {missingValidation.map((item) => item.name).join('、')}
                      {'。整体分数不能代表这些类别的效果。 '}
                    </p>
                  ) : null}
                </AlertBox>
              ) : null}
            </section>
            <aside aria-label="本次训练摘要">
              <Typography.Title level={5} style={{ marginBlock: 0 }}>
                <Database size={17} />
                {'本次训练'}
              </Typography.Title>
              <div>
                <Typography.Text type="secondary">{'冻结的数据集版本'}</Typography.Text>
                <strong>{selectedVersion?.name ?? '待选择'}</strong>
              </div>
              {selectedVersion?.report.splits ? (
                <div>
                  {entries(splitLabels ?? {}).map(([key, label]) => (
                    <span key={key}>
                      {label}
                      <b>{selectedVersion.report.splits[key].toLocaleString()}</b>
                    </span>
                  ))}
                </div>
              ) : null}
              <dl>
                <div>
                  <dt>{'起始权重'}</dt>
                  <dd>{weightLabel}</dd>
                </div>
                <div>
                  <dt>{'训练方式'}</dt>
                  <dd>{source.endsWith('.pt') ? '从预训练权重开始' : '项目模型微调'}</dd>
                </div>
                <div>
                  <dt>{'轮数 / 输入尺寸'}</dt>
                  <dd>
                    {form.epochs}
                    {' 轮 / '}
                    {form.image_size}
                    {' px'}
                  </dd>
                </div>
              </dl>
              {referenceTask ? (
                <p aria-live="polite">
                  {differences.length
                    ? '与参考模型不同的参数：' + differences.join('、')
                    : '训练参数与参考模型一致'}
                </p>
              ) : null}
              <Flex component="label" vertical gap={4}>
                <span>{'运行设备'}</span>
                <SelectInput
                  value={form.device}
                  onUpdateValue={(value) => {
                    form.device = value
                  }}
                  aria-label="运行设备"
                  options={devices}
                  disabled={busy}
                />
              </Flex>
              {environment && !environment.installed ? (
                <AlertBox type="warning" showIcon={false}>
                  {environment.message}
                  <ActionButton size="tiny" onClick={initialize}>
                    {'重新检查'}
                  </ActionButton>
                </AlertBox>
              ) : null}
              {error ? (
                <AlertBox type="error" showIcon={false} role="alert">
                  {error}
                </AlertBox>
              ) : null}
              <ActionButton
                type="primary"
                block
                loading={busy}
                disabled={busy || loading || !valid || !environment?.installed}
                onClick={submit}
              >
                {'开始训练'}
              </ActionButton>
              <ActionButton
                text
                disabled={busy}
                onClick={() => {
                  props.onClose?.()
                }}
              >
                {'取消'}
              </ActionButton>
              {!source.endsWith('.pt') ? <p>{'使用所选权重开始新一轮微调。'}</p> : null}
            </aside>
          </BusinessGrid>
        </AppDialog>
      </>
    )
  }
})
