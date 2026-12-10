import { Flex } from 'antd'
import { ActionButton, AlertBox, CheckInput, StatusTag, TextInput } from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterPaint, derive, observe, onDispose, state, view } from '../../lib/viewModel'
import { projectPath } from '../projects/api'
import ValidationImageDialog from './ValidationImageDialog'
import { type ReviewImage, reviewLabels, type ValidationRun } from './api'

type Props = {
  projectId: string
  image: ReviewImage
  revision: number
  sourceCategory?: string
  emptyDraft: boolean
  readonly: boolean
  prepare: (complete: boolean) => Promise<number | null>
} & {
  onBusy?: (...args: [value: boolean]) => void
  onUpdated?: (...args: [image: ReviewImage]) => void
  onReload?: (...args: []) => void
  onNext?: (...args: []) => void
}
export default view<Props>((props) => {
  const note = state(''),
    error = state(''),
    busy = state(false),
    saved = state(''),
    sourceRun = state<ValidationRun | null>(null),
    loadingSource = state(false)
  const advance = state(false)
  const controller = new AbortController()
  const status = derive(() =>
    props.image.review.status !== 'pending' &&
    props.revision !== props.image.review.annotation_revision
      ? 'pending'
      : props.image.review.status,
  )
  observe(
    () => props.image,
    () => {
      note.value = props.image.review.note
      error.value = ''
      saved.value = ''
      sourceRun.value = null
    },
    { immediate: true },
  )
  async function update(value: 'confirmed' | 'corrected' | 'pending') {
    if (props.readonly || busy.value) return
    busy.value = true
    props.onBusy?.(true)
    error.value = ''
    saved.value = ''
    let completed = false
    try {
      const revision = await props.prepare(value !== 'pending')
      if (revision === null) {
        error.value = '标注尚未保存成功，请先处理保存提示。'
        return
      }
      const image = await request<ReviewImage>(
        `${projectPath(props.projectId)}/reviews/${props.image.review.run_id}/${props.image.id}`,
        {
          method: 'PUT',
          body: JSON.stringify({
            status: value,
            version: props.image.review.version,
            annotation_revision: revision,
            note: note.value,
          }),
          signal: controller.signal,
        },
      )
      props.onUpdated?.(image)
      await afterPaint()
      completed = value !== 'pending'
      saved.value = value === 'pending' ? '已重新加入待复核' : '复核结果已保存，可继续下一张'
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      busy.value = false
      props.onBusy?.(false)
    }
    if (completed && advance.value) props.onNext?.()
  }
  async function source() {
    const imageId = props.image.id
    loadingSource.value = true
    error.value = ''
    try {
      const result = await request<ValidationRun>(
        `${projectPath(props.projectId)}/validations/${props.image.review.run_id}`,
        { signal: controller.signal },
      )
      if (!controller.signal.aborted && props.image.id === imageId) sourceRun.value = result
    } catch (cause) {
      if (!controller.signal.aborted) error.value = message(cause)
    } finally {
      loadingSource.value = false
    }
  }
  onDispose(() => controller.abort())
  const bindings = { status, loadingSource, busy, note, advance, error, saved, sourceRun }
  return () => {
    const status = bindings.status.value

    const loadingSource = bindings.loadingSource.value
    const busy = bindings.busy.value
    const note = bindings.note.value
    const advance = bindings.advance.value
    const error = bindings.error.value
    const saved = bindings.saved.value
    const sourceRun = bindings.sourceRun.value
    const { image, revision, readonly, emptyDraft, projectId, sourceCategory } = props
    return (
      <>
        <section aria-label="问题复核操作">
          <div>
            <StatusTag size="small" type={status === 'pending' ? 'warning' : 'success'}>
              {reviewLabels[status]}
            </StatusTag>
            <strong title={image.review.run_name}>{image.review.model_name}</strong>
            <span>
              {'原验证：误检 '}
              {image.review.fp}
              {' · 漏检 '}
              {image.review.fn}
            </span>
            <ActionButton size="small" loading={loadingSource} disabled={busy} onClick={source}>
              {'查看原验证画面'}
            </ActionButton>
          </div>
          <p>
            {' 来源数据集 '}
            {image.review.dataset_name}
            {' · 当前编辑工作区标注'}
            {image.review.stale || revision !== image.review.annotation_revision ? (
              <span>{' · 标注已更新，请再次复核'}</span>
            ) : null}
          </p>
          <Flex wrap gap="small" align="center">
            <TextInput
              value={note}
              onUpdateValue={(value) => {
                bindings.note.value = value
              }}
              inputProps={{ 'aria-label': '复核备注' }}
              placeholder="复核备注（可选）"
              maxLength={1000}
              disabled={readonly || busy}
            />
            <ActionButton
              disabled={readonly || busy}
              onClick={() => {
                update('confirmed')
              }}
            >
              {'标注无误'}
            </ActionButton>
            <ActionButton
              type="primary"
              disabled={readonly || busy}
              loading={busy}
              onClick={() => {
                update('corrected')
              }}
            >
              {'标注已修正'}
            </ActionButton>
            {status !== 'pending' ? (
              <ActionButton
                disabled={readonly || busy}
                onClick={() => {
                  update('pending')
                }}
              >
                {'重新复核'}
              </ActionButton>
            ) : null}
            {!readonly || busy ? (
              <CheckInput
                checked={advance}
                onUpdateChecked={(value) => {
                  bindings.advance.value = value
                }}
                disabled={busy}
              >
                {'保存后打开下一张待复核图'}
              </CheckInput>
            ) : null}
          </Flex>
          {emptyDraft ? <p>{'确认复核时会保存标注；空标注将标记为无目标。'}</p> : null}
          {error ? (
            <AlertBox type="error" showIcon={false} role="alert">
              {error}
              <ActionButton
                size="tiny"
                disabled={busy}
                onClick={() => {
                  props.onReload?.()
                }}
              >
                {'重新加载复核信息'}
              </ActionButton>
            </AlertBox>
          ) : null}
          {saved ? <p role="status">{saved}</p> : null}
        </section>
        {sourceRun ? (
          <ValidationImageDialog
            projectId={projectId}
            run={sourceRun}
            categoryId={sourceCategory}
            imageId={image.id}
            previous={false}
            next={false}
            onClose={() => {
              bindings.sourceRun.value = null
            }}
          />
        ) : null}
      </>
    )
  }
})
