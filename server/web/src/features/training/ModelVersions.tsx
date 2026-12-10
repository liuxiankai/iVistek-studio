import { RecordChoice } from '../../components/RecordChoice'
import { Typography, Flex, Card, Statistic } from 'antd'
import { ArrowUpRight, Box, Database, Download, FileOutput, FlaskConical } from 'lucide-react'
import { ActionButton } from '../../components/controls'
import { message, request } from '../../lib/http'
import { RouteLink } from '../../lib/navigation'
import { derive, observe, state, view } from '../../lib/viewModel'
import { managesProject, runsModels } from '../accounts/session'
import type { DatasetVersion } from '../datasets/api'
import { dateLabel, type Project, projectPath } from '../projects/api'
import { metricLabels, type ModelVersion } from './api'
import ModelExportDialog from './ModelExportDialog'
type Props = {
  models: ModelVersion[]
  project: Project
  firstPage: boolean
  taskCount: number
} & {}
export default view<Props>((props) => {
  const picked = state('')
  const model = derive(
    () => props.models.find((item) => item.id === picked.value) ?? props.models[0],
  )
  const exporting = state<ModelVersion | null>(null)
  const dataset = state<DatasetVersion>()
  const sourceError = state('')
  const reload = state(0)
  const base = projectPath(props.project.id)
  observe(
    [() => model.value?.dataset_id, reload],
    async ([id], _, onCleanup) => {
      dataset.value = undefined
      sourceError.value = ''
      if (!id) return
      const controller = new AbortController()
      onCleanup(() => controller.abort())
      try {
        const result = await request<DatasetVersion>(base + '/datasets/' + encodeURIComponent(id), {
          signal: controller.signal,
        })
        if (!controller.signal.aborted) dataset.value = result
      } catch (error) {
        if (!controller.signal.aborted) sourceError.value = message(error)
      }
    },
    { immediate: true },
  )
  const metrics = derive(() =>
    Object.entries(metricLabels).filter(([key]) => Number.isFinite(model.value?.metrics[key])),
  )
  const bindings = { model, picked, metrics, dataset, sourceError, reload, exporting }
  return () => {
    const model = bindings.model.value

    const metrics = bindings.metrics.value
    const dataset = bindings.dataset.value
    const sourceError = bindings.sourceError.value

    const exporting = bindings.exporting.value
    const { models, firstPage, project, taskCount } = props
    return (
      <>
        {model ? (
          <Flex wrap gap={16} align="start" className="md-workspace">
            <Card title="模型版本" size="small">
              <Flex
                component="section"
                className="md-records"
                aria-label="选择模型版本"
                vertical
                gap={4}
              >
                {models.map((item, index) => (
                  <RecordChoice
                    key={item.id}
                    name={item.name}
                    selected={model.id === item.id}
                    meta={
                      <>
                        {dateLabel(item.created_at)}
                        {firstPage && index === 0 ? ' · 最新生成' : ''}
                      </>
                    }
                    onClick={() => {
                      bindings.picked.value = item.id
                    }}
                  />
                ))}
              </Flex>
            </Card>
            <Card className="md-detail">
              <Flex vertical gap={24} component="article" key={model.id} aria-label="模型版本详情">
                <Flex component="header" wrap gap="middle" justify="space-between" align="center">
                  <div>
                    <Typography.Title level={4} style={{ marginBlock: 0 }}>
                      {model.name}
                    </Typography.Title>
                    <p className="md-subtle">
                      {' 生成于 '}
                      {dateLabel(model.created_at)}
                      {model.image_size ? (
                        <>
                          {' · 输入尺寸 '}
                          {model.image_size}
                          {' px'}
                        </>
                      ) : null}
                    </p>
                  </div>
                  <Flex wrap gap="small">
                    <RouteLink
                      to={{ path: base + '/validation', query: { compareModel: model.id } }}
                    >
                      {({ href, navigate }) => (
                        <>
                          <ActionButton tag="a" href={href} onClick={navigate}>
                            {'对比验证结果'}
                          </ActionButton>
                        </>
                      )}
                    </RouteLink>
                    {!(project.archived || !runsModels(project)) ? (
                      <RouteLink to={{ path: base + '/validation', query: { model: model.id } }}>
                        {({ href, navigate }) => (
                          <>
                            <ActionButton tag="a" type="primary" href={href} onClick={navigate}>
                              <FlaskConical size={15} />
                              {'验证模型'}
                            </ActionButton>
                          </>
                        )}
                      </RouteLink>
                    ) : null}
                  </Flex>
                </Flex>
                <Flex component="section" vertical gap={12}>
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'训练结果'}
                  </Typography.Title>
                  {metrics.length ? (
                    <Flex wrap gap={8} className="md-metrics">
                      {metrics.map(([key, label]) => (
                        <Statistic
                          key={key}
                          title={label}
                          value={(model.metrics[key]! * 100).toFixed(1)}
                          precision={1}
                          suffix="%"
                        />
                      ))}
                    </Flex>
                  ) : (
                    <p>{'此版本没有记录训练指标。'}</p>
                  )}
                </Flex>
                <Flex wrap gap={16} className="md-pair">
                  <Card size="small" title="来源数据集">
                    <Flex component="section" align="start" vertical gap={8}>
                      {model.dataset_id ? (
                        <RouteLink
                          to={{ path: base + '/datasets', query: { version: model.dataset_id } }}
                        >
                          <Database size={16} />
                          {dataset?.name || '查看数据集版本'}
                          <ArrowUpRight size={14} />
                        </RouteLink>
                      ) : (
                        <p>{'未记录来源数据集。'}</p>
                      )}
                      {dataset?.report?.splits ? (
                        <p>
                          {' 训练 '}
                          {dataset.report.splits.train}
                          {' 张 · 验证 '}
                          {dataset.report.splits.val}
                          {' 张 · 测试 '}
                          {dataset.report.splits.test}
                          {' 张 '}
                        </p>
                      ) : null}
                      {sourceError ? (
                        <p role="status">
                          {sourceError}
                          <ActionButton
                            text
                            onClick={() => {
                              bindings.reload.value++
                            }}
                          >
                            {'重试'}
                          </ActionButton>
                        </p>
                      ) : null}
                      <RouteLink to={{ path: base + '/training', query: { task: model.id } }}>
                        {'查看来源训练 '}
                        <ArrowUpRight size={14} />
                      </RouteLink>
                    </Flex>
                  </Card>
                  <Card size="small" title="模型文件">
                    <Flex component="footer" vertical align="start" gap={12}>
                      <div>
                        <p>
                          {'best.pt · '}
                          {(model.size_bytes / 1024 ** 2).toFixed(1)}
                          {' MiB'}
                        </p>
                      </div>
                      {managesProject(project) ? (
                        <Flex wrap gap="small">
                          <ActionButton
                            tag="a"
                            href={'/api' + base + '/models/' + model.id + '/download'}
                            size="small"
                          >
                            <Download size={14} />
                            {'下载 best.pt'}
                          </ActionButton>
                          <ActionButton
                            size="small"
                            onClick={() => {
                              bindings.exporting.value = model
                            }}
                          >
                            <FileOutput size={14} />
                            {'导出 ONNX'}
                          </ActionButton>
                        </Flex>
                      ) : null}
                    </Flex>
                  </Card>
                </Flex>
              </Flex>
            </Card>
          </Flex>
        ) : (
          <Card size="small">
            <Box size={30} />
            <Typography.Title level={5} style={{ marginBlock: 0 }}>
              {'暂无模型版本'}
            </Typography.Title>
            <p>{'训练成功并保存权重后，模型版本会出现在这里。'}</p>
            <RouteLink to={taskCount ? { query: { view: 'tasks' } } : base + '/datasets'}>
              {taskCount ? '查看训练任务' : '查看数据集版本'}
            </RouteLink>
          </Card>
        )}
        {exporting ? (
          <ModelExportDialog
            model={exporting}
            project={project}
            onClose={() => {
              bindings.exporting.value = null
            }}
          />
        ) : null}
      </>
    )
  }
})
