import { Upload } from 'antd'
import { BusinessGrid } from '../../components/BusinessGrid'
import { Flex } from 'antd'
import AppDialog from '../../components/AppDialog'
import {
  ActionButton,
  AlertBox,
  FormField,
  SelectInput,
  TextInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { afterMount, state, view } from '../../lib/viewModel'
import AnnotationCanvas from '../annotations/AnnotationCanvas'
import type { Box } from '../annotations/api'
import { type Category, categoryLabel, projectPath } from '../projects/api'
import type { ReferenceProfile } from './api'
type Props = { projectId: string; category: Category } & { onClose?: (...args: []) => void }
export default view<Props>((props) => {
  const path = `${projectPath(props.projectId)}/categories/${props.category.id}/ai`
  const profile = state<ReferenceProfile>(),
    error = state(''),
    busy = state(false),
    feedback = state('')
  const src = state(''),
    width = state(0),
    height = state(0),
    boxes = state<Box[]>([]),
    selected = state('')
  const kind = state<'example' | 'counterexample'>('example'),
    note = state('')
  async function load() {
    try {
      profile.value = await request<ReferenceProfile>(path)
      error.value = ''
    } catch (e) {
      error.value = message(e)
    }
  }
  async function action(operation: () => Promise<ReferenceProfile>) {
    busy.value = true
    error.value = ''
    feedback.value = ''
    try {
      profile.value = await operation()
      feedback.value = '参考资料已保存'
    } catch (e) {
      error.value = message(e)
    } finally {
      busy.value = false
    }
  }
  async function choose(file: File) {
    error.value = ''
    src.value = ''
    boxes.value = []
    if (file.size > 5_000_000) {
      error.value = '参考图片不能超过 5 MB'
      return
    }
    try {
      const value = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = reject
        reader.readAsDataURL(file)
      })
      const image = new Image()
      image.src = value
      await image.decode()
      if (image.naturalWidth * image.naturalHeight > 40_000_000) throw new Error('图片像素过多')
      width.value = image.naturalWidth
      height.value = image.naturalHeight
      src.value = value
    } catch {
      error.value = '参考图片无法读取，请选择 JPEG 或 PNG 图片'
    }
  }
  function regionChanged(value: Box[]) {
    boxes.value = value.slice(-1)
  }
  async function add() {
    if (!profile.value || !boxes.value[0]) return
    const { x, y, width, height } = boxes.value[0]
    const before = profile.value.revision
    await action(() =>
      request<ReferenceProfile>(`${path}/references`, {
        method: 'POST',
        body: JSON.stringify({
          revision: before,
          kind: kind.value,
          note: note.value,
          image_base64: src.value.split(',')[1],
          region: { x, y, width, height },
        }),
      }),
    )
    if (profile.value.revision > before) {
      src.value = ''
      boxes.value = []
      note.value = ''
    }
  }
  function wholeImage() {
    boxes.value = [
      {
        id: crypto.randomUUID(),
        category_id: props.category.id,
        kind: 'bbox',
        x: 0,
        y: 0,
        width: 1,
        height: 1,
      },
    ]
  }
  afterMount(load)
  const bindings = {
    busy,
    error,
    feedback,
    profile,
    kind,
    note,
    src,
    width,
    height,
    boxes,
    selected,
  }
  return () => {
    const busy = bindings.busy.value
    const error = bindings.error.value
    const feedback = bindings.feedback.value
    const profile = bindings.profile.value

    const kind = bindings.kind.value
    const note = bindings.note.value
    const src = bindings.src.value
    const width = bindings.width.value
    const height = bindings.height.value
    const boxes = bindings.boxes.value
    const selected = bindings.selected.value
    const { category } = props
    return (
      <>
        <AppDialog
          title={`类别参考资料 · ${categoryLabel(category)}`}
          wide
          busy={busy}
          onClose={() => {
            props.onClose?.()
          }}
        >
          <Flex vertical gap="middle">
            {error ? (
              <AlertBox type="error" showIcon={false}>
                {error}
                <ActionButton text onClick={load}>
                  {'重新载入'}
                </ActionButton>
              </AlertBox>
            ) : null}
            {feedback ? (
              <AlertBox type="success" showIcon={false}>
                {feedback}
              </AlertBox>
            ) : null}
            {profile ? (
              <>
                <FormField label="识别与标注规则">
                  <TextInput
                    value={profile.instructions}
                    onUpdateValue={(value) => {
                      profile.instructions = value
                    }}
                    multiline
                    maxLength={2000}
                    disabled={busy}
                    placeholder="描述外观特征、易混淆零件，以及遮挡时的标注规则"
                  />
                </FormField>
                <ActionButton
                  disabled={busy}
                  onClick={() => {
                    action(() =>
                      request(path, {
                        method: 'PUT',
                        body: JSON.stringify({
                          revision: profile!.revision,
                          instructions: profile!.instructions,
                        }),
                      }),
                    )
                  }}
                >
                  {'保存说明'}
                </ActionButton>
                <BusinessGrid>
                  {(profile.references ?? []).map((reference) => (
                    <article key={reference.id}>
                      <img
                        width={80}
                        height={60}
                        style={{ display: 'block', objectFit: 'contain', maxWidth: '100%' }}
                        src={`/api${path}/references/${reference.id}`}
                        alt="类别参考图片"
                      />
                      <strong>{reference.kind === 'example' ? '正向样例' : '易混淆反例'}</strong>
                      <p>{reference.note || '未填写说明'}</p>
                      <ActionButton
                        size="small"
                        type="error"
                        disabled={busy}
                        onClick={() => {
                          action(() =>
                            request(
                              `${path}/references/${reference.id}?revision=${profile!.revision}`,
                              {
                                method: 'DELETE',
                              },
                            ),
                          )
                        }}
                      >
                        {'删除样例'}
                      </ActionButton>
                    </article>
                  ))}
                </BusinessGrid>
                <p>
                  {
                    ' 每类最多 8 张。至少一张正向样例才能生成候选标注。优先使用实际装配照片；上传后请框出参考零件。 '
                  }
                </p>
                <Upload
                  accept="image/jpeg,image/png,image/webp"
                  showUploadList={false}
                  disabled={busy || profile.references.length >= 8}
                  beforeUpload={(file) => {
                    void choose(file)
                    return Upload.LIST_IGNORE
                  }}
                >
                  <ActionButton disabled={busy || profile.references.length >= 8}>
                    添加参考图片
                  </ActionButton>
                </Upload>
                {src ? (
                  <>
                    <div>
                      <AnnotationCanvas
                        src={src}
                        width={width}
                        height={height}
                        boxes={boxes}
                        categories={[category]}
                        category={category.id}
                        selected={selected}
                        readonly={busy}
                        onChange={regionChanged}
                        onSelect={(event) => {
                          bindings.selected.value = event
                        }}
                      />
                    </div>
                    <ActionButton disabled={busy} onClick={wholeImage}>
                      {'整张图片就是参考零件'}
                    </ActionButton>
                    <FormField label="样例类型">
                      <SelectInput
                        value={kind}
                        onUpdateValue={(value) => {
                          bindings.kind.value = value
                        }}
                        disabled={busy}
                        options={[
                          { label: '正向样例', value: 'example' },
                          { label: '易混淆反例（不能识别成该类）', value: 'counterexample' },
                        ]}
                      />
                    </FormField>
                    <TextInput
                      value={note}
                      onUpdateValue={(value) => {
                        bindings.note.value = value
                      }}
                      disabled={busy}
                      maxLength={500}
                      placeholder="说明此图片的特征或容易混淆的原因"
                    />
                    <ActionButton type="primary" disabled={busy || !boxes.length} onClick={add}>
                      {'保存框选样例'}
                    </ActionButton>
                  </>
                ) : null}
              </>
            ) : null}
          </Flex>
          <Flex justify="end" wrap gap="small" style={{ marginBlockStart: 16 }}>
            <ActionButton
              disabled={busy}
              onClick={() => {
                props.onClose?.()
              }}
            >
              {'关闭'}
            </ActionButton>
          </Flex>
        </AppDialog>
      </>
    )
  }
})
