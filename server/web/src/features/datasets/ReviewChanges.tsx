import { Alert, Button, Flex, Tag, Typography } from 'antd'
import PagePagination from '../../components/PagePagination'
import { message, request } from '../../lib/http'
import { derive, onDispose, state, view } from '../../lib/viewModel'
import AnnotationCanvas from '../annotations/AnnotationCanvas'
import { imageUrl, projectPath } from '../projects/api'
import { reviewLabels } from '../validation/api'
import {
  type ComparedImage,
  type DatasetOptions,
  type DatasetPreview,
  type DatasetVersion,
  type ReviewChange,
  splitLabels,
} from './api'
type Props = {
  projectId: string
  runId: string
  preview: DatasetPreview
  base: DatasetVersion
  options: DatasetOptions
  rows: ReviewChange[]
} & {}
export default view<Props>((props) => {
  const labels = {
    changed: '标注变化',
    unchanged: '标注相同',
    added: '新增图片',
    trashed: '已移入回收站',
    unfinished: '已清空标注',
  }
  const groups = derive(() => ({
    review: props.rows
      .filter((row) => row.status !== null)
      .sort(
        (a, b) =>
          Number(a.change === 'unchanged') - Number(b.change === 'unchanged') ||
          a.filename.localeCompare(b.filename),
      ),
    other: props.rows
      .filter((row) => row.status === null)
      .sort((a, b) => a.filename.localeCompare(b.filename)),
  }))
  const group = state<'review' | 'other'>(
      groups.value.review.length || !groups.value.other.length ? 'review' : 'other',
    ),
    page = state(1),
    size = state(12),
    selected = state<ReviewChange | null>(null),
    detail = state<{ before: ComparedImage | null; after: ComparedImage | null } | null>(null),
    error = state('')
  const visible = derive(() =>
    groups.value[group.value].slice((page.value - 1) * size.value, page.value * size.value),
  )
  const changed = derive(() => groups.value.review.filter((row) => row.change === 'changed').length)
  let controller: AbortController | undefined
  function close() {
    controller?.abort()
    selected.value = null
    detail.value = null
    error.value = ''
  }
  function choose(value: 'review' | 'other') {
    close()
    group.value = value
    page.value = 1
  }
  async function open(row: ReviewChange) {
    close()
    selected.value = row
    const active = new AbortController()
    controller = active
    const query = new URLSearchParams({
      review_run: props.runId,
      image_id: row.id,
      fingerprint: props.preview.fingerprint,
    })
    try {
      const data = await request<{
        detail: { before: ComparedImage | null; after: ComparedImage | null }
      }>(`${projectPath(props.projectId)}/datasets/preview?${query}`, {
        method: 'POST',
        body: JSON.stringify(props.options),
        signal: active.signal,
        timeoutMs: 120000,
      })
      if (!active.signal.aborted) detail.value = data.detail
    } catch (cause) {
      if (!active.signal.aborted) error.value = message(cause)
    }
  }
  onDispose(close)
  const sides = derive(() =>
    (['before', 'after'] as const).map((key) => {
      const image = detail.value?.[key]
      return {
        key,
        image,
        title: key === 'before' ? '基础快照' : '拟创建版本',
        categories:
          key === 'before' ? props.base.report.categories : props.preview.report.categories,
        boxes:
          image?.objects.map((b) => ({
            ...b,
            id: b.id.replaceAll('-', ''),
            category_id: b.category_id.replaceAll('-', ''),
          })) ?? [],
      }
    }),
  )
  const edits = derive(() => {
    if (!detail.value?.before || !detail.value.after || selected.value?.change !== 'changed')
      return ''
    const old = new Map(detail.value.before.objects.map((box) => [box.id, box]))
    let added = 0,
      moved = 0,
      resized = 0,
      reclassified = 0
    for (const box of detail.value.after.objects) {
      const prior = old.get(box.id)
      if (!prior) {
        added++
        continue
      }
      old.delete(box.id)
      if (prior.x !== box.x || prior.y !== box.y) moved++
      if (prior.width !== box.width || prior.height !== box.height) resized++
      if (prior.category_id !== box.category_id) reclassified++
    }
    return [
      [added, '新增'],
      [old.size, '删除'],
      [moved, '位置调整'],
      [resized, '尺寸调整'],
      [reclassified, '类别调整'],
    ]
      .filter(([count]) => count)
      .map(([count, label]) => `${label} ${count} 个框`)
      .join(' · ')
  })
  const bindings = {
    groups,
    changed,
    selected,
    error,
    detail,
    edits,
    sides,
    group,
    visible,
    page,
    size,
  }
  return () => {
    const groups = bindings.groups.value
    const changed = bindings.changed.value
    const selected = bindings.selected.value
    const error = bindings.error.value
    const detail = bindings.detail.value
    const edits = bindings.edits.value
    const sides = bindings.sides.value

    const group = bindings.group.value
    const visible = bindings.visible.value

    const page = bindings.page.value
    const size = bindings.size.value
    const { projectId } = props
    return (
      <>
        <section aria-label="版本图片变化">
          <Flex align="baseline" wrap gap="small">
            <Typography.Title level={5} style={{ marginBlock: 0 }}>
              图片变化
            </Typography.Title>
            <Typography.Text type="secondary">
              本次复核 {groups.review.length} 张，其中 {changed} 张标注变化
            </Typography.Text>
          </Flex>
          {selected ? (
            <>
              <Flex align="center" wrap gap="small">
                <Button size="small" onClick={close}>
                  返回列表
                </Button>
                <Typography.Text strong>{selected.filename}</Typography.Text>
                <Tag bordered={false}>{labels[selected.change]}</Tag>
              </Flex>
              {error ? (
                <Alert type="error" showIcon role="alert" message={error} />
              ) : detail ? (
                <>
                  {edits ? <Typography.Text type="secondary">{edits}</Typography.Text> : null}
                  <Flex gap="middle" wrap>
                    {(sides ?? []).map((side) => (
                      <figure key={side.key} style={{ margin: 0, flex: '1 1 320px', minWidth: 0 }}>
                        <figcaption>
                          <Flex align="baseline" gap="small">
                            <Typography.Text strong>{side.title}</Typography.Text>
                            {side.image ? (
                              <Typography.Text type="secondary">
                                {side.boxes.length ? side.boxes.length + ' 个目标' : '已确认无目标'}
                              </Typography.Text>
                            ) : null}
                          </Flex>
                        </figcaption>
                        {side.image ? (
                          <div>
                            <AnnotationCanvas
                              src={
                                selected.change === 'trashed'
                                  ? '/api' +
                                    projectPath(projectId) +
                                    '/recycle-bin/' +
                                    selected.id +
                                    '/thumbnail'
                                  : imageUrl(projectId, selected.id, 'original')
                              }
                              width={side.image.width}
                              height={side.image.height}
                              boxes={side.boxes}
                              categories={side.categories}
                              category=""
                              selected=""
                              readonly
                              allowDraw={false}
                            />
                          </div>
                        ) : (
                          <Typography.Text type="secondary">
                            {side.key === 'before' ? '基础版本未包含此图' : '当前方案未纳入此图'}
                          </Typography.Text>
                        )}
                      </figure>
                    ))}
                  </Flex>
                </>
              ) : (
                <Typography.Text type="secondary" role="status">
                  正在读取图片对照…
                </Typography.Text>
              )}
            </>
          ) : (
            <>
              <Flex gap="small" wrap role="group" aria-label="变化来源">
                <Button
                  aria-pressed={group === 'review'}
                  type={group === 'review' ? 'primary' : 'default'}
                  onClick={() => {
                    choose('review')
                  }}
                >
                  本次复核图片
                  <Typography.Text
                    type={group === 'review' ? undefined : 'secondary'}
                    style={{ marginInlineStart: 6 }}
                  >
                    {groups.review.length}
                  </Typography.Text>
                </Button>
                <Button
                  aria-pressed={group === 'other'}
                  type={group === 'other' ? 'primary' : 'default'}
                  onClick={() => {
                    choose('other')
                  }}
                >
                  其他工作区改动
                  <Typography.Text
                    type={group === 'other' ? undefined : 'secondary'}
                    style={{ marginInlineStart: 6 }}
                  >
                    {groups.other.length}
                  </Typography.Text>
                </Button>
              </Flex>
              {visible.length ? (
                <Flex vertical gap={4}>
                  {(visible ?? []).map((row) => (
                    <Button
                      key={row.id}
                      block
                      aria-label={'对照 ' + row.filename}
                      onClick={() => {
                        open(row)
                      }}
                      style={{
                        height: 'auto',
                        textAlign: 'start',
                        justifyContent: 'start',
                        padding: '8px 12px',
                      }}
                    >
                      <Flex align="center" gap="small" wrap style={{ width: '100%', minWidth: 0 }}>
                        <Typography.Text strong ellipsis title={row.filename}>
                          {row.filename}
                        </Typography.Text>
                        <Typography.Text type="secondary">
                          {row.status ? reviewLabels[row.status] : '工作区'}
                        </Typography.Text>
                        <Typography.Text type="secondary">
                          {row.after_split
                            ? splitLabels[row.after_split]
                            : row.before_split
                              ? splitLabels[row.before_split] + ' → 未纳入'
                              : '未纳入'}
                        </Typography.Text>
                        <Tag
                          bordered={false}
                          color={row.change === 'unchanged' ? undefined : 'processing'}
                        >
                          {labels[row.change]}
                        </Tag>
                        <span aria-hidden="true" style={{ marginInlineStart: 'auto' }}>
                          {'›'}
                        </span>
                      </Flex>
                    </Button>
                  ))}
                </Flex>
              ) : (
                <Typography.Text type="secondary">
                  {group === 'review' ? '此次验证尚无复核图片。' : '其余工作区图片没有变化。'}
                </Typography.Text>
              )}
              {groups[group].length > 12 ? (
                <PagePagination
                  page={page}
                  pageSize={size}
                  total={groups[group].length}
                  onChange={(event) => {
                    bindings.page.value = event
                  }}
                  onSizeChange={(value) => {
                    bindings.size.value = value
                    bindings.page.value = 1
                  }}
                />
              ) : null}
            </>
          )}
        </section>
      </>
    )
  }
})
