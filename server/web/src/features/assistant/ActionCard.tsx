import { Disclosure } from '../../components/Disclosure'
import { Fragment } from 'react'
import { ActionButton, AlertBox, StatusTag } from '../../components/controls'
import { RouteLink } from '../../lib/navigation'
import { derive, view } from '../../lib/viewModel'
import { type Action, states } from './api'

type Props = { action: Action; busy: boolean } & {
  onDecide?: (...args: [action: string, decision: 'confirm' | 'reject']) => void
  onCancel?: (...args: [action: string]) => void
}
export default view<Props>((props) => {
  const labels: Record<string, string> = {
    name: '任务名称',
    description: '说明',
    dataset_id: '数据集编号',
    model_id: '模型编号',
    base_model_id: '初始模型编号',
    preset: '预训练权重',
    epochs: '训练轮数',
    image_size: '输入尺寸',
    batch: '批量大小',
    device: '运行设备',
    seed: '随机种子',
    workers: '数据加载进程',
    amp: '混合精度',
    image_cache: '图片缓存',
    split: '验证集合',
    confidence: '置信度阈值',
    match_iou: '匹配 IoU',
    base_version_id: '基础数据集编号',
    batch_ids: '导入批次',
    train_percent: '训练集比例 (%)',
    val_percent: '验证集比例 (%)',
    test_percent: '测试集比例 (%)',
  }
  const parameters = derive(() =>
    Object.entries(props.action.preview.parameters).filter(
      ([key]) => !['image_ids', 'category_ids'].includes(key),
    ),
  )
  const link = derive(() => {
    const { id, tab } = props.action.result
    if (!id || !tab || !props.action.project_id) return ''
    const query = tab === 'ai-tasks' ? 'job' : tab === 'datasets' ? 'version' : 'task'
    return `/projects/${props.action.project_id}/${tab}?${query}=${encodeURIComponent(id)}`
  })
  const canCancel = derive(
    () =>
      !!props.action.project_id &&
      props.action.state === 'submitted' &&
      props.action.tool !== 'create_dataset' &&
      ['queued', 'preparing', 'running', 'uploading', 'training'].includes(
        props.action.progress?.state || '',
      ),
  )
  function value(v: unknown) {
    return v === null
      ? '无'
      : typeof v === 'boolean'
        ? v
          ? '开启'
          : '关闭'
        : Array.isArray(v)
          ? v.length
            ? v.join('、')
            : '全部批次'
          : String(v)
  }
  const bindings = { parameters, link, canCancel }
  return () => {
    const parameters = bindings.parameters.value
    const link = bindings.link.value
    const canCancel = bindings.canCancel.value
    const { action, busy } = props
    return (
      <>
        <section aria-label="待执行操作">
          <div>
            <strong>{action.preview.title}</strong>
            <StatusTag size="small" bordered={false}>
              {states[action.state] || action.state}
            </StatusTag>
          </div>
          <p>
            {' 项目：'}
            {action.preview.project}
            {action.preview.dataset ? (
              <span>
                {' · 数据集：'}
                {action.preview.dataset}
              </span>
            ) : null}
            {action.preview.model ? (
              <span>
                {' · 模型：'}
                {action.preview.model}
              </span>
            ) : null}
          </p>
          <dl>
            {(parameters ?? []).map(([key, v]) => (
              <Fragment key={key}>
                <dt>{labels[key] || key}</dt>
                <dd>{value(v)}</dd>
              </Fragment>
            ))}
          </dl>
          {action.preview.images ? (
            <>
              <strong>
                {'本次 '}
                {action.preview.images.length}
                {' 张图片'}
              </strong>
              <Disclosure label={<> {'查看图片范围'} </>}>
                {(action.preview.images ?? []).map((image) => (
                  <p key={image.id}>{image.filename}</p>
                ))}
              </Disclosure>
            </>
          ) : null}
          {action.preview.categories ? (
            <p>
              {' 类别：'}
              {action.preview.categories.map((c) => `${c.name} ${c.description}`).join('、')}
            </p>
          ) : null}
          {action.preview.report ? (
            <>
              <p>
                {' 纳入 '}
                {action.preview.report.total}
                {' 张 · 排除未完成 '}
                {action.preview.report.excluded}
                {' 张 '}
              </p>
              {(action.preview.report.warnings ?? []).map((warning) => (
                <AlertBox key={warning} type="warning" showIcon={false}>
                  {warning}
                </AlertBox>
              ))}
              <Disclosure label={<> {'查看划分与类别覆盖'} </>}>
                <p>
                  {' 训练 '}
                  {action.preview.report.splits.train}
                  {' · 验证 '}
                  {action.preview.report.splits.val}
                  {' · 测试 '}
                  {action.preview.report.splits.test}
                </p>
                {(action.preview.report.categories ?? []).map((category) => (
                  <p key={category.name}>
                    {category.name}
                    {'：训练 '}
                    {category.train}
                    {' / 验证 '}
                    {category.val}
                    {' / 测试 '}
                    {category.test}
                  </p>
                ))}
              </Disclosure>
            </>
          ) : null}
          {action.preview.notice ? <p>{action.preview.notice}</p> : null}
          {action.error || action.progress?.error ? (
            <AlertBox type="error" showIcon={false}>
              {action.error || action.progress?.error}
            </AlertBox>
          ) : null}
          {action.progress?.state ? (
            <p>
              {' 任务状态：'}
              {states[action.progress.state] || action.progress.state}
              {action.progress.epoch !== undefined ? (
                <span>
                  {' · 第 '}
                  {action.progress.epoch}
                  {' 轮'}
                </span>
              ) : null}
              {action.progress.total !== undefined ? (
                <span>
                  {' · '}
                  {action.progress.completed || 0}
                  {'/'}
                  {action.progress.total}
                </span>
              ) : null}
            </p>
          ) : null}
          <div>
            {!action.project_id ? (
              <p>{'目标项目已删除，此操作不能继续执行。'}</p>
            ) : ['pending', 'failed', 'interrupted'].includes(action.state) ? (
              <>
                <ActionButton
                  type="primary"
                  disabled={busy}
                  onClick={() => {
                    props.onDecide?.(action.id, 'confirm')
                  }}
                >
                  {action.state === 'pending' ? '确认执行' : '重试同一操作'}
                </ActionButton>
                <ActionButton
                  disabled={busy}
                  onClick={() => {
                    props.onDecide?.(action.id, 'reject')
                  }}
                >
                  {'拒绝'}
                </ActionButton>
              </>
            ) : null}
            {link ? <RouteLink to={link}>{'查看任务结果'}</RouteLink> : null}
            {canCancel ? (
              <ActionButton
                disabled={busy}
                onClick={() => {
                  props.onCancel?.(action.id)
                }}
              >
                {'取消任务'}
              </ActionButton>
            ) : null}
          </div>
        </section>
      </>
    )
  }
})
