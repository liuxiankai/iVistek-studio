import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex } from 'antd'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  NumberInput,
  SelectInput,
  TextInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import type { DatasetVersion } from '../datasets/api'
import { type Page, projectPath } from '../projects/api'
import type { ModelVersion, TrainingEnvironment } from '../training/api'
import ModelInputSizeHint from '../training/ModelInputSizeHint'
import type { ValidationOptions, ValidationRun } from './api'

type Props = {
  projectId: string
  retry?: ValidationRun | null
  modelId?: string
  comparisonBase?: ValidationRun | null
} & { onClose?: (...args: []) => void; onCreated?: (...args: [run: ValidationRun]) => void }
export default view<Props>((props) => {
  const source = props.comparisonBase ?? props.retry
  const form = state<ValidationOptions>(
    source
      ? {
          ...source.options,
          request_id: crypto.randomUUID(),
          name: `${source.name.slice(0, 70)} ${props.comparisonBase ? '对比' : '重试'}`,
          model_id: props.comparisonBase ? (props.modelId ?? '') : source.model_id,
          comparison_base_id: props.comparisonBase?.id ?? null,
          dataset_id: source.dataset_id,
        }
      : {
          request_id: crypto.randomUUID(),
          name: '',
          model_id: props.modelId ?? '',
          dataset_id: '',
          split: 'val',
          confidence: 0.25,
          match_iou: 0.5,
          image_size: 640,
          device: 'auto',
        },
  )
  const models = state<ModelVersion[]>([]),
    datasets = state<DatasetVersion[]>([])
  const modelPage = state(0),
    datasetPage = state(0),
    modelTotal = state(0),
    datasetTotal = state(0)
  const busy = state(false),
    loading = state(false),
    error = state(''),
    environment = state<TrainingEnvironment | null>(null)
  const controller = new AbortController(),
    base = projectPath(props.projectId)
  const selectedDataset = derive(() =>
    datasets.value.find((item) => item.id === form.value.dataset_id),
  )
  const imageCount = derive(() => selectedDataset.value?.report.splits[form.value.split] ?? 0)
  const modelTrainingSize = derive(
    () => models.value.find((item) => item.id === form.value.model_id)?.image_size,
  )
  const modelOptions = derive(() =>
    models.value
      .filter((item) => item.id !== props.comparisonBase?.model_id)
      .map((item) => ({ value: item.id, label: item.name })),
  )
  const valid = derive(
    () =>
      form.value.name.trim() &&
      form.value.model_id &&
      imageCount.value > 0 &&
      form.value.confidence >= 0.001 &&
      form.value.confidence <= 1 &&
      form.value.match_iou > 0 &&
      form.value.match_iou <= 1 &&
      form.value.image_size >= 64 &&
      form.value.image_size <= 1280 &&
      form.value.image_size % 32 === 0,
  )
  observe(
    () => [
      form.value.name,
      form.value.model_id,
      form.value.dataset_id,
      form.value.split,
      form.value.confidence,
      form.value.match_iou,
      form.value.image_size,
      form.value.device,
    ],
    () => {
      form.value.request_id = crypto.randomUUID()
    },
  )
  async function more(kind: 'models' | 'datasets') {
    if (loading.value) return
    loading.value = true
    error.value = ''
    try {
      if (kind === 'models') {
        const result = await request<Page<ModelVersion>>(
          `${base}/models?page=${modelPage.value + 1}`,
          { signal: controller.signal },
        )
        models.value = [
          ...new Map([...models.value, ...result.items].map((item) => [item.id, item])).values(),
        ]
        modelPage.value++
        modelTotal.value = result.total
      } else {
        const result = await request<Page<DatasetVersion>>(
          `${base}/datasets?page=${datasetPage.value + 1}`,
          { signal: controller.signal },
        )
        datasets.value = [
          ...new Map([...datasets.value, ...result.items].map((item) => [item.id, item])).values(),
        ]
        datasetPage.value++
        datasetTotal.value = result.total
      }
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  async function checkEnvironment() {
    try {
      environment.value = await request<TrainingEnvironment>('/inference/environment', {
        signal: controller.signal,
      })
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    }
  }
  async function submit() {
    if (busy.value || !valid.value) return
    busy.value = true
    error.value = ''
    try {
      props.onCreated?.(
        await request<ValidationRun>(`${base}/validations`, {
          method: 'POST',
          body: JSON.stringify(form.value),
          signal: controller.signal,
        }),
      )
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
    }
  }
  afterMount(async () => {
    await checkEnvironment()
    await more('models')
    await more('datasets')
    if (form.value.model_id && !models.value.some((item) => item.id === form.value.model_id)) {
      try {
        models.value.unshift(
          await request<ModelVersion>(`${base}/models/${form.value.model_id}`, {
            signal: controller.signal,
          }),
        )
      } catch (cause) {
        if (!controller.signal.aborted) error.value = message(cause)
      }
    }
    if (!form.value.model_id) form.value.model_id = modelOptions.value[0]?.value ?? ''
    const model = models.value.find((item) => item.id === form.value.model_id)
    if (!form.value.dataset_id && model) form.value.dataset_id = model.dataset_id
    if (
      form.value.dataset_id &&
      !datasets.value.some((item) => item.id === form.value.dataset_id)
    ) {
      try {
        datasets.value.unshift(
          await request<DatasetVersion>(`${base}/datasets/${form.value.dataset_id}`, {
            signal: controller.signal,
          }),
        )
      } catch (cause) {
        if (!controller.signal.aborted) error.value = message(cause)
      }
    }
  })
  onDispose(() => controller.abort())
  const bindings = {
    busy,
    environment,
    form,
    modelOptions,
    modelPage,
    modelTotal,
    loading,
    models,
    datasets,
    datasetPage,
    datasetTotal,
    imageCount,
    modelTrainingSize,
    selectedDataset,
    error,
    valid,
  }
  return () => {
    const busy = bindings.busy.value
    const environment = bindings.environment.value

    const form = bindings.form.value
    const modelOptions = bindings.modelOptions.value
    const modelPage = bindings.modelPage.value
    const modelTotal = bindings.modelTotal.value
    const loading = bindings.loading.value
    const models = bindings.models.value
    const datasets = bindings.datasets.value
    const datasetPage = bindings.datasetPage.value
    const datasetTotal = bindings.datasetTotal.value
    const imageCount = bindings.imageCount.value
    const modelTrainingSize = bindings.modelTrainingSize.value
    const selectedDataset = bindings.selectedDataset.value
    const error = bindings.error.value
    const valid = bindings.valid.value
    const { comparisonBase } = props
    return (
      <>
        <AppDialog
          title="创建模型验证"
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <p>{'选择已训练模型，对固定版本的标注进行验证。关闭页面不影响验证任务。'}</p>
            {comparisonBase ? (
              <AlertBox type="info" showIcon={false}>
                {'使用与“'}
                {comparisonBase.name}
                {'”相同的数据、阈值和输入尺寸。选择其他模型完成验证后，即可比较结果。'}
              </AlertBox>
            ) : null}
            {environment && !environment.installed ? (
              <AlertBox type="warning" showIcon={false}>
                {environment.message}
                <ActionButton size="tiny" onClick={checkEnvironment}>
                  {'重新检查'}
                </ActionButton>
              </AlertBox>
            ) : null}
            <Flex component="label" vertical gap={4}>
              <span>{'验证名称'}</span>
              <TextInput
                value={form.name}
                onUpdateValue={(value) => {
                  form.name = value
                }}
                inputProps={{ 'aria-label': '验证名称' }}
                placeholder="例如：V2 现场样本验证"
                maxLength={80}
                disabled={busy}
              />
            </Flex>
            <Flex component="label" vertical gap={4}>
              <span>{'模型版本'}</span>
              <SelectInput
                value={form.model_id}
                onUpdateValue={(value) => {
                  form.model_id = value
                }}
                aria-label="模型版本"
                filterable
                options={modelOptions}
                disabled={busy}
                placeholder="选择训练完成的模型"
              />
            </Flex>
            {modelPage * 20 < modelTotal ? (
              <ActionButton
                size="tiny"
                loading={loading}
                onClick={() => {
                  more('models')
                }}
              >
                {'加载更多模型'}
              </ActionButton>
            ) : null}
            {!loading && !models.length ? <p>{'还没有可验证的模型，请先完成一次训练。'}</p> : null}
            <Flex component="label" vertical gap={4}>
              <span>{'数据集版本'}</span>
              <SelectInput
                value={form.dataset_id}
                onUpdateValue={(value) => {
                  form.dataset_id = value
                }}
                aria-label="数据集版本"
                filterable
                options={datasets.map((item) => ({ value: item.id, label: item.name }))}
                disabled={busy || !!comparisonBase}
              />
            </Flex>
            {datasetPage * 20 < datasetTotal ? (
              <ActionButton
                size="tiny"
                loading={loading}
                onClick={() => {
                  more('datasets')
                }}
              >
                {'加载更多数据集'}
              </ActionButton>
            ) : null}
            <BusinessGrid>
              <Flex component="label" vertical gap={4}>
                <span>{'验证范围'}</span>
                <SelectInput
                  value={form.split}
                  onUpdateValue={(value) => {
                    form.split = value
                  }}
                  aria-label="验证范围"
                  disabled={busy || !!comparisonBase}
                  options={[
                    { value: 'val', label: '验证集 · 调参分析' },
                    { value: 'test', label: '测试集 · 最终验收' },
                  ]}
                />
              </Flex>
              <Flex component="label" vertical gap={4}>
                <span>{'运行设备'}</span>
                <SelectInput
                  value={form.device}
                  onUpdateValue={(value) => {
                    form.device = value
                  }}
                  aria-label="运行设备"
                  disabled={busy}
                  options={[
                    { value: 'auto', label: '自动选择（优先 GPU）' },
                    { value: 'cpu', label: 'CPU' },
                    { value: '0', label: 'GPU 0' },
                  ]}
                />
              </Flex>
              <Flex component="label" vertical gap={4}>
                <span>{'置信度阈值'}</span>
                <NumberInput
                  value={form.confidence}
                  onUpdateValue={(value) => {
                    form.confidence = value
                  }}
                  inputProps={{ 'aria-label': '置信度阈值' }}
                  min={0.001}
                  max={1}
                  step={0.05}
                  disabled={busy || !!comparisonBase}
                  updateValueOnInput={false}
                />
              </Flex>
              <Flex component="label" vertical gap={4}>
                <span>{'匹配 IoU 阈值'}</span>
                <NumberInput
                  value={form.match_iou}
                  onUpdateValue={(value) => {
                    form.match_iou = value
                  }}
                  inputProps={{ 'aria-label': '匹配 IoU 阈值' }}
                  min={0.01}
                  max={1}
                  step={0.05}
                  disabled={busy || !!comparisonBase}
                  updateValueOnInput={false}
                />
              </Flex>
            </BusinessGrid>
            <p>
              {
                ' 置信度越高，保留的预测越少。类别相同且预测框与标注框的重叠程度达到 IoU 阈值，才算正确检测。 '
              }
            </p>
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
                disabled={busy || !!comparisonBase}
                updateValueOnInput={false}
              />
            </Flex>
            <p>
              {' 本次共 '}
              {imageCount}
              {' 张图片。验证集可用于调参；测试集建议仅在方案确定后用于验收。 '}
            </p>
            <ModelInputSizeHint
              trainingSize={modelTrainingSize}
              currentSize={form.image_size}
              disabled={busy}
              locked={!!comparisonBase}
              onApply={(event) => {
                form.image_size = event
              }}
            />
            {selectedDataset && !imageCount ? (
              <AlertBox type="warning" showIcon={false}>
                {'所选划分没有图片，请切换验证范围或数据集版本。'}
              </AlertBox>
            ) : null}
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <ActionButton
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              {'取消'}
            </ActionButton>
            <ActionButton
              type="primary"
              loading={busy}
              disabled={busy || loading || !valid || !environment?.installed}
              onClick={submit}
            >
              {'开始验证'}
            </ActionButton>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
