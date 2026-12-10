import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex } from 'antd'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  CheckInput,
  FormField,
  NumberInput,
  SelectInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { derive, observe, onDispose, state, view } from '../../lib/viewModel'
import {
  type Category,
  categoryLabel,
  type DataImage,
  imageUrl,
  type Page,
  projectPath,
} from '../projects/api'
import type { ModelVersion } from '../training/api'
import { inputSizeOptions } from '../training/modelInputSize'
import ModelInputSizeHint from '../training/ModelInputSizeHint'
import AnnotationCanvas from './AnnotationCanvas'
import { type AnnotationDocument, annotationPath, type Box, cloneDraft } from './api'
type Candidate = Box & { confidence: number }
interface Suggestions {
  image_id: string
  model_id: string
  revision: number
  width: number
  height: number
  candidates: Candidate[]
  skipped: number
  limit_reached: boolean
  untrained_category_ids: string[]
}
type Props = {
  projectId: string
  image: DataImage
  categories: Category[]
  revision: number
  existing: Box[]
  modelId: string
} & {
  onClose?: (...args: []) => void
  onAdopt?: (...args: [boxes: Box[], modelId: string]) => void
}
export default view<Props>((props) => {
  const model = state(props.modelId),
    confidence = state(0.25),
    imageSize = state(640),
    device = state('auto')
  const models = state<ModelVersion[]>([]),
    modelPage = state(0),
    total = state(0),
    loading = state(false)
  const generating = state(false),
    applying = state(false),
    error = state(''),
    modelError = state('')
  const result = state<Suggestions>(),
    selected = state<string[]>([])
  const chosen = derive(
    () => result.value?.candidates.filter((box) => selected.value.includes(box.id)) ?? [],
  )
  const preview = derive(() => props.existing.concat(chosen.value))
  const options = derive(() => models.value.map((item) => ({ label: item.name, value: item.id })))
  const modelTrainingSize = derive(
    () => models.value.find((item) => item.id === model.value)?.image_size,
  )
  const untrained = derive(() =>
    props.categories
      .filter((c) => result.value?.untrained_category_ids.includes(c.id))
      .map(categoryLabel)
      .join('、'),
  )
  const controller = new AbortController()
  let operation: AbortController | undefined,
    generation = 0
  function discard() {
    generation++
    operation?.abort()
    generating.value = false
    result.value = undefined
    selected.value = []
    error.value = ''
  }
  observe([model, confidence, imageSize, device], discard)
  async function loadModels() {
    if (loading.value) return
    loading.value = true
    modelError.value = ''
    try {
      const response = await request<Page<ModelVersion>>(
        `${projectPath(props.projectId)}/models?page=${modelPage.value + 1}`,
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      models.value.push(...response.items)
      total.value = response.total
      modelPage.value++
      if (!model.value) model.value = response.items[0]?.id ?? ''
    } catch (cause) {
      if (!controller.signal.aborted) modelError.value = message(cause)
    } finally {
      loading.value = false
    }
  }
  function valid(value: Suggestions) {
    return (
      value.image_id === props.image.id &&
      value.model_id === model.value &&
      value.revision === props.revision &&
      value.width === props.image.width &&
      value.height === props.image.height &&
      Array.isArray(value.candidates) &&
      value.candidates.length <= 1000 &&
      Array.isArray(value.untrained_category_ids) &&
      typeof value.limit_reached === 'boolean' &&
      Number.isInteger(value.skipped) &&
      value.skipped >= 0 &&
      new Set(value.candidates.map((b) => b.id)).size === value.candidates.length &&
      value.candidates.every(
        (box) =>
          typeof box.id === 'string' &&
          /^[0-9a-f-]{32,36}$/i.test(box.id) &&
          box.kind === 'bbox' &&
          props.categories.some((c) => c.id === box.category_id.replaceAll('-', '')) &&
          [box.x, box.y, box.width, box.height, box.confidence].every(Number.isFinite) &&
          box.x >= 0 &&
          box.y >= 0 &&
          box.width > 0 &&
          box.height > 0 &&
          box.x + box.width <= 1.000000001 &&
          box.y + box.height <= 1.000000001 &&
          box.confidence >= 0 &&
          box.confidence <= 1,
      )
    )
  }
  async function generate() {
    if (!model.value || generating.value || applying.value) return
    discard()
    const run = generation
    const current = new AbortController()
    operation = current
    generating.value = true
    try {
      const value = await request<Suggestions>(
        `${annotationPath(props.projectId, props.image.id)}/suggestions`,
        {
          method: 'POST',
          signal: current.signal,
          timeoutMs: 65000,
          body: JSON.stringify({
            model_id: model.value,
            revision: props.revision,
            confidence: confidence.value,
            image_size: imageSize.value,
            device: device.value,
          }),
        },
      )
      if (run !== generation || current.signal.aborted) return
      if (!valid(value)) throw new Error('候选框与当前图片、类别或标注版本不匹配，请重新生成。')
      value.candidates = value.candidates.map((box) => ({
        ...box,
        id: box.id.replaceAll('-', ''),
        category_id: box.category_id.replaceAll('-', ''),
      }))
      result.value = value
      selected.value = value.candidates.map((box) => box.id)
    } catch (cause) {
      if (run === generation && !current.signal.aborted) error.value = message(cause)
    } finally {
      if (run === generation) generating.value = false
    }
  }
  async function adopt() {
    if (!result.value || !chosen.value.length || applying.value) return
    if (props.existing.length + chosen.value.length > 2000) {
      error.value = '采纳后超过每张 2000 个目标上限，请减少勾选。'
      return
    }
    applying.value = true
    error.value = ''
    const boxes = cloneDraft({ state: 'completed', objects: chosen.value }).objects
    try {
      const saved = await request<AnnotationDocument>(
        annotationPath(props.projectId, props.image.id),
        { signal: controller.signal, cache: 'no-store' },
      )
      if (controller.signal.aborted) return
      if (saved.revision !== props.revision)
        throw new Error('标注已在其他页面更新，请关闭辅助标注并重新载入，已有标注未改变。')
      props.onAdopt?.(boxes, model.value)
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      applying.value = false
    }
  }
  void loadModels()
  onDispose(() => {
    discard()
    controller.abort()
  })
  const bindings = {
    applying,
    model,
    options,
    loading,
    generating,
    confidence,
    imageSize,
    modelTrainingSize,
    device,
    modelError,
    models,
    total,
    error,
    result,
    untrained,
    preview,
    selected,
    chosen,
  }
  return () => {
    const applying = bindings.applying.value
    const model = bindings.model.value
    const options = bindings.options.value
    const loading = bindings.loading.value
    const generating = bindings.generating.value
    const confidence = bindings.confidence.value
    const imageSize = bindings.imageSize.value

    const modelTrainingSize = bindings.modelTrainingSize.value
    const device = bindings.device.value
    const modelError = bindings.modelError.value
    const models = bindings.models.value
    const total = bindings.total.value
    const error = bindings.error.value
    const result = bindings.result.value
    const untrained = bindings.untrained.value

    const preview = bindings.preview.value
    const selected = bindings.selected.value
    const chosen = bindings.chosen.value
    const { existing, projectId, image, categories } = props
    return (
      <>
        <AppDialog
          title="模型辅助标注"
          wide
          busy={applying}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            <AlertBox type="info" showIcon={false}>
              {
                '为当前图片生成候选框，勾选采纳后自动保存为已标注。已有人工标注保留，请检查误框、漏框和类别。'
              }
            </AlertBox>
            <div>
              <FormField label="项目模型">
                <SelectInput
                  value={model}
                  onUpdateValue={(value) => {
                    bindings.model.value = value
                  }}
                  options={options}
                  loading={loading}
                  disabled={generating || applying}
                  placeholder="选择本项目已训练的模型"
                  aria-label="辅助标注模型"
                />
              </FormField>
              <FormField label="置信度">
                <NumberInput
                  value={confidence}
                  onUpdateValue={(value) => {
                    bindings.confidence.value = value
                  }}
                  min={0.001}
                  max={1}
                  step={0.05}
                  precision={3}
                  disabled={generating || applying}
                  inputProps={{ 'aria-label': '辅助标注置信度' }}
                />
              </FormField>
              <FormField label="输入尺寸">
                <SelectInput
                  value={imageSize}
                  onUpdateValue={(value) => {
                    bindings.imageSize.value = value
                  }}
                  options={inputSizeOptions(modelTrainingSize)}
                  disabled={generating || applying}
                  aria-label="辅助标注输入尺寸"
                />
              </FormField>
              <FormField label="设备">
                <SelectInput
                  value={device}
                  onUpdateValue={(value) => {
                    bindings.device.value = value
                  }}
                  options={[
                    { label: '自动选择', value: 'auto' },
                    { label: 'CPU', value: 'cpu' },
                    { label: 'GPU 0', value: '0' },
                  ]}
                  disabled={generating || applying}
                  aria-label="辅助标注设备"
                />
              </FormField>
            </div>
            {modelError ? (
              <AlertBox type="error" showIcon={false}>
                {modelError}
                <ActionButton size="small" onClick={loadModels}>
                  {'重试读取模型'}
                </ActionButton>
              </AlertBox>
            ) : null}
            <ModelInputSizeHint
              trainingSize={modelTrainingSize}
              currentSize={imageSize}
              disabled={generating || applying}
              onApply={(event) => {
                bindings.imageSize.value = event
              }}
            />
            {models.length < total ? (
              <ActionButton size="small" disabled={loading || applying} onClick={loadModels}>
                {'加载更多模型'}
              </ActionButton>
            ) : null}
            {!loading && !models.length && !modelError ? (
              <p>
                {' 本项目还没有已完成的模型。请先人工标注首批数据、创建数据集版本并训练模型。 '}
              </p>
            ) : null}
            <div>
              <ActionButton
                type="primary"
                disabled={!model || confidence == null || generating || applying}
                onClick={generate}
              >
                {generating ? '正在生成…' : '生成候选框'}
              </ActionButton>
              {generating ? <ActionButton onClick={discard}>{'取消生成'}</ActionButton> : null}
              <span>{'只处理当前图片；推理资源忙时可稍后重试。'}</span>
            </div>
            {error ? (
              <AlertBox type="error" showIcon={false} role="alert">
                {error}
              </AlertBox>
            ) : null}
            {result ? (
              <>
                {result.limit_reached || untrained ? (
                  <AlertBox type="warning" showIcon={false}>
                    {result.limit_reached ? '预测达到数量上限，候选结果可能不完整。' : ''}
                    {untrained ? `此模型未训练以下类别，请人工补标：${untrained}。` : ''}
                  </AlertBox>
                ) : null}
                <p>
                  {' 已有 '}
                  {existing.length}
                  {' 个标注保留；生成 '}
                  {result.candidates.length}
                  {' 个候选框，已过滤 '}
                  {result.skipped}
                  {' 个同类别高度重叠框（IoU ≥ 0.8）。无候选框不等于图片无目标。 '}
                </p>
                <BusinessGrid>
                  <AnnotationCanvas
                    src={imageUrl(projectId, image.id, 'original')}
                    width={image.width}
                    height={image.height}
                    boxes={preview}
                    categories={categories}
                    category=""
                    selected=""
                    readonly
                  />
                  <div>
                    <strong>{'勾选需要采纳的候选框'}</strong>
                    <div>
                      <ActionButton
                        size="tiny"
                        disabled={applying}
                        onClick={() => {
                          bindings.selected.value = result.candidates.map((b) => b.id)
                        }}
                      >
                        {'全选'}
                      </ActionButton>
                      <ActionButton
                        size="tiny"
                        disabled={applying}
                        onClick={() => {
                          bindings.selected.value = []
                        }}
                      >
                        {'全不选'}
                      </ActionButton>
                    </div>
                    {(result.candidates ?? []).map((box, index) => (
                      <label key={box.id}>
                        <CheckInput
                          checked={selected.includes(box.id)}
                          disabled={applying}
                          aria-label={`采纳候选框 ${index + 1}`}
                          onUpdateChecked={(checked) =>
                            (bindings.selected.value = checked
                              ? [...selected, box.id]
                              : selected.filter((id) => id !== box.id))
                          }
                        />
                        {index + 1}
                        {' · '}
                        {categories.find((c) => c.id === box.category_id)?.description ||
                          categories.find((c) => c.id === box.category_id)?.name}
                        {' · '}
                        {(box.confidence * 100).toFixed(0)}
                        {'%'}
                      </label>
                    ))}
                    {!result.candidates.length ? (
                      <p>{' 没有可新增的候选框。可调整阈值或继续人工标注。 '}</p>
                    ) : null}
                  </div>
                </BusinessGrid>
                <p>
                  {
                    ' 预览包含已有标注及勾选的候选框。采纳后可在工作台移动、缩放、改类别或删除，并可撤销整次采纳。 '
                  }
                </p>
              </>
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <ActionButton
              disabled={applying}
              onClick={() => {
                props.onClose?.()
              }}
            >
              {'关闭'}
            </ActionButton>
            <ActionButton
              type="primary"
              disabled={
                !chosen.length || generating || applying || existing.length + chosen.length > 2000
              }
              loading={applying}
              onClick={adopt}
            >
              {'采纳选中框（'}
              {chosen.length}
              {'）'}
            </ActionButton>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
