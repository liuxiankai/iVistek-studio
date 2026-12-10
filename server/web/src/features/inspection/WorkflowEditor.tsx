import { Alert, Tag, Select, InputNumber, Input } from 'antd'
import { Flex, Typography, Card, Button } from 'antd'
import {
  ArrowLeft,
  ChevronRight,
  Copy,
  ImagePlus,
  Play,
  Save,
  Settings2,
  Trash2,
  Workflow as WorkflowIcon,
} from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, DynamicIcon, useNotices } from '../../components/controls'
import { message, request } from '../../lib/http'
import { beforeLeave } from '../../lib/navigation'
import { derive, entries, mutable, observe, state, view } from '../../lib/viewModel'
import ReferenceCalibration from './ReferenceCalibration'
import TrialPanel from './TrialPanel'
import {
  type Application,
  type Definition,
  type Device,
  type Directory,
  modes,
  observationText,
  operators,
  presets,
  regionNames,
  type Regions,
  type Result,
  type Template,
} from './types'
import {
  blocks,
  editableDefinition,
  incomingDetector,
  type Issue,
  presetWorkflow,
  type Workflow,
} from './workflow'
import WorkflowCanvas from './WorkflowCanvas'

type Props = {
  base: string
  directory: Directory
  definition: Definition
  device?: Device
  application?: Application
  template?: Template
} & { onClose?: (...args: []) => void; onSaved?: (...args: []) => void }
export default view<Props>((props) => {
  const draft = mutable({
    name: props.application?.draft.name ?? props.definition.name,
    definition: editableDefinition(props.definition),
    camera_id: props.application?.draft.camera_id ?? props.device?.cameras[0]?.id ?? '',
    sample_fps: props.application?.draft.sample_fps ?? 5,
    regions: JSON.parse(JSON.stringify(props.application?.draft.regions ?? {})) as Regions,
  })
  const graph = derive(() => draft.definition.workflow)
  const selected = state(''),
    active = derive(() => graph.value.nodes.find((n) => n.id === selected.value))
  const detector = derive(() => incomingDetector(graph.value, selected.value))
  const nodeModel = derive(() =>
    props.directory.models.find((m) => m.id === detector.value?.model_id),
  )
  const canvas = state<{ focus: (id: string) => void }>()
  const baseline = state(JSON.stringify(draft)),
    rename = state<HTMLInputElement>()
  const error = state(''),
    issues = state<Issue[]>([]),
    busy = state(false),
    testing = state(false)
  const choice = state(''),
    panel = state<'trial' | 'sample' | ''>(''),
    result = state<Result>(),
    notes = useNotices()
  const previewDevice = state(props.device?.id ?? '')
  const trialDevice = derive(
    () => props.device ?? props.directory.devices.find((d) => d.id === previewDevice.value),
  )
  const deviceCompute = derive(() =>
    graph.value.nodes.some((n) => n.kind === 'detect' && n.compute === 'device'),
  )
  const currentResult = derive(() => result.value?.items?.find((i) => i.node_id === selected.value))
  const detectedCount = derive(() => {
    const n = active.value
    return n?.kind === 'detect'
      ? (result.value?.boxes?.filter(
          (b) => b.model_id === n.model_id && b.confidence >= n.confidence,
        ).length ?? 0)
      : 0
  })
  const title = derive({
    get: () => (props.device ? draft.name : draft.definition.name),
    set: (value: string) => {
      if (props.device) draft.name = value
      else draft.definition.name = value
    },
  })
  const dirty = derive(() => JSON.stringify(draft) !== baseline.value)
  function canLeave() {
    return !dirty.value || window.confirm('放弃尚未保存的工作流更改？')
  }
  beforeLeave(canLeave)
  function close() {
    if (!busy.value && canLeave()) props.onClose?.()
  }
  function select(id: string) {
    selected.value = id
  }
  function change(graph: Workflow) {
    draft.definition.workflow = graph
  }
  function remove() {
    const id = selected.value
    change({
      ...graph.value,
      nodes: graph.value.nodes.filter((n) => n.id !== id),
      edges: graph.value.edges.filter((e) => e.source !== id && e.target !== id),
    })
    select('')
  }
  function changeCamera() {
    draft.regions = {}
    for (const n of graph.value.nodes) if (n.kind === 'reference') n.sample = null
    result.value = undefined
  }
  function chooseTemplate() {
    if (!choice.value) return
    const saved = props.directory.templates.find((t) => t.id === choice.value)
    const next = saved
      ? editableDefinition(saved.definition)
      : presetWorkflow(choice.value, props.directory.models)
    if (draft.name === draft.definition.name) draft.name = next.name
    draft.definition = next
    draft.regions = {}
    choice.value = ''
    select('')
  }
  function setModel(value: string) {
    const node = active.value
    if (node?.kind !== 'detect') return
    const previousClasses =
      props.directory.models.find((m) => m.id === node.model_id)?.classes ?? []
    node.model_id = value || null
    const classes = props.directory.models.find((m) => m.id === node.model_id)?.classes ?? []
    for (const edge of graph.value.edges.filter((e) => e.source === node.id)) {
      const next = graph.value.nodes.find((n) => n.id === edge.target)
      if (next?.kind === 'count' && !classes.includes(next.category))
        next.category = classes[0] ?? ''
      if (
        next?.kind === 'kit' &&
        next.parts.length === previousClasses.length &&
        next.parts.every((p) => previousClasses.includes(p.category) && p.expected === 1)
      )
        next.parts = classes.map((category) => ({ category, expected: 1 }))
    }
  }
  function focusIssue(issue: Issue) {
    select(issue.node)
    if (issue.node) canvas.value?.focus(issue.node)
  }
  async function trial() {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      issues.value = await request<Issue[]>(props.base + '/workflow-check', {
        method: 'POST',
        body: JSON.stringify(draft.definition),
      })
      if (issues.value.length) focusIssue(issues.value[0])
      else panel.value = 'trial'
    } catch (e) {
      error.value = message(e)
    } finally {
      busy.value = false
    }
  }
  async function save(copy = false) {
    if (busy.value) return
    error.value = ''
    if (!title.value.trim()) {
      error.value = '请填写名称'
      rename.value?.focus()
      return
    }
    if (props.device && !draft.camera_id) {
      error.value = '请选择摄像头'
      return
    }
    busy.value = true
    try {
      if (props.device) {
        const app = props.application
        const regions = Object.fromEntries(
          Object.entries(draft.regions).filter(([k]) => regionNames(draft.definition).includes(k)),
        )
        await request(
          props.base + '/devices/' + props.device.id + '/apps' + (app ? '/' + app.id : ''),
          {
            method: app ? 'PUT' : 'POST',
            body: JSON.stringify({ revision: app?.revision ?? 0, draft: { ...draft, regions } }),
          },
        )
      } else {
        const t = copy ? undefined : props.template
        const definition =
          copy && draft.definition.name.trim() === props.template?.definition.name
            ? { ...draft.definition, name: draft.definition.name.trim().slice(0, 75) + '（副本）' }
            : draft.definition
        await request(props.base + '/templates' + (t ? '/' + t.id : ''), {
          method: t ? 'PUT' : 'POST',
          body: JSON.stringify({ revision: t?.revision ?? 0, definition }),
        })
      }
      baseline.value = JSON.stringify(draft)
      notes.success(props.device ? '应用草稿已保存' : '模板已保存')
      props.onSaved?.()
    } catch (e) {
      error.value = message(e)
    } finally {
      busy.value = false
    }
  }
  observe(
    () => [draft.definition, draft.regions, draft.camera_id],
    () => {
      issues.value = []
      result.value = undefined
      error.value = ''
    },
    { deep: true, flush: 'sync' },
  )
  const bindings = {
    busy,
    rename,
    title,
    dirty,
    error,
    canvas,
    graph,
    selected,
    issues,
    result,
    active,
    nodeModel,
    panel,
    currentResult,
    detectedCount,
    choice,
    testing,
    deviceCompute,
    previewDevice,
    trialDevice,
  }
  return () => {
    const busy = bindings.busy.value

    const title = bindings.title.value
    const dirty = bindings.dirty.value
    const error = bindings.error.value

    const graph = bindings.graph.value
    const selected = bindings.selected.value
    const issues = bindings.issues.value
    const result = bindings.result.value
    const active = bindings.active.value

    const nodeModel = bindings.nodeModel.value

    const panel = bindings.panel.value
    const currentResult = bindings.currentResult.value

    const detectedCount = bindings.detectedCount.value
    const choice = bindings.choice.value

    const testing = bindings.testing.value
    const deviceCompute = bindings.deviceCompute.value
    const previewDevice = bindings.previewDevice.value
    const trialDevice = bindings.trialDevice.value
    const { device, template, directory, base } = props
    return (
      <>
        <div>
          <Flex
            className="inspection-editor-head"
            align="center"
            justify="space-between"
            wrap
            gap="middle"
          >
            <Flex align="center" gap={10}>
              <ActionButton quaternary circle aria-label="返回列表" disabled={busy} onClick={close}>
                <ArrowLeft size={19} />
              </ActionButton>
              <Flex vertical>
                <Typography.Text type="secondary">
                  {device ? device.name + ' / 应用配置' : '检测模板 / 工作流编辑器'}
                </Typography.Text>

                <Input
                  variant="borderless"
                  className="inspection-editor-name"
                  ref={(element) => bindings.rename.bind(element?.input ?? null)}
                  value={title}
                  onChange={(event) => {
                    bindings.title.value = event.currentTarget.value
                  }}
                  maxLength={80}
                  aria-label={device ? '应用名称' : '模板名称'}
                />
              </Flex>
              {dirty && <Tag color="gold">未保存</Tag>}
            </Flex>
            <Flex wrap gap="small" align="center">
              {template ? (
                <ActionButton
                  quaternary
                  disabled={busy}
                  onClick={() => {
                    save(true)
                  }}
                >
                  <Copy size={15} />
                  {'另存为新模板'}
                </ActionButton>
              ) : null}
              <ActionButton secondary disabled={busy} onClick={trial}>
                <Play size={15} />
                {'试运行'}
              </ActionButton>
              <ActionButton
                type="primary"
                disabled={busy}
                onClick={() => {
                  save()
                }}
              >
                <Save size={15} />
                {'保存草稿'}
              </ActionButton>
            </Flex>
          </Flex>
          {error ? <Alert type="error" showIcon title={error} /> : null}
          <div className="inspection-editor" inert={busy}>
            <WorkflowCanvas
              ref={bindings.canvas.bind}
              graph={graph}
              mode={draft.definition.mode}
              models={directory.models}
              selected={selected}
              issues={issues}
              results={result}
              onSelect={select}
              onChange={change}
            />
            <Card
              size="small"
              className="inspection-inspector"
              title={active ? '节点设置' : '工作流设置'}
              extra={
                active && (
                  <Button
                    type="text"
                    size="small"
                    title="工作流设置"
                    aria-label="工作流设置"
                    icon={<Settings2 size={16} />}
                    onClick={() => select('')}
                  />
                )
              }
            >
              {issues.length ? (
                <Alert
                  type="warning"
                  showIcon
                  title="试运行前需补全"
                  description={
                    <Flex vertical>
                      {(issues ?? []).map((item, i) => (
                        <Button
                          key={i}
                          size="small"
                          type="link"
                          onClick={() => {
                            focusIssue(item)
                          }}
                        >
                          {graph.nodes.find((n) => n.id === item.node)?.name}
                          {item.message}
                          <ChevronRight size={12} />
                        </Button>
                      ))}
                    </Flex>
                  }
                />
              ) : null}
              {active ? (
                <>
                  <Flex align="center" gap={8}>
                    <span data-color={blocks[active.kind].color}>
                      <DynamicIcon icon={blocks[active.kind].icon} size={19} />
                    </span>
                    <b>{blocks[active.kind].label}</b>
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    {'节点名称'}
                    <Input
                      value={active.name}
                      onChange={(event) => {
                        active.name = event.currentTarget.value.trim()
                      }}
                      maxLength={80}
                    />
                  </Flex>
                  {active.kind === 'input' ? (
                    <Flex component="label" vertical gap={4}>
                      {'触发方式'}
                      <Select
                        aria-label="触发方式"
                        virtual={false}
                        value={draft.definition.mode}
                        onChange={(value: string) => {
                          draft.definition.mode = value as typeof draft.definition.mode
                        }}
                      >
                        {entries(modes ?? {}).map(([k, m]) => (
                          <Select.Option key={k} value={k}>
                            {m}
                          </Select.Option>
                        ))}
                      </Select>
                    </Flex>
                  ) : null}
                  {active.kind === 'detect' ? (
                    <>
                      <Flex component="label" vertical gap={4}>
                        {'模型版本'}
                        <Select
                          aria-label="模型版本"
                          virtual={false}
                          value={active.model_id ?? ''}
                          onChange={setModel}
                        >
                          <Select.Option value="">{'选择模型版本'}</Select.Option>
                          {(directory.models ?? []).map((m) => (
                            <Select.Option key={m.id} value={m.id}>
                              {m.project_name}
                              {' / '}
                              {m.name}
                            </Select.Option>
                          ))}
                        </Select>
                      </Flex>
                      <Flex component="label" vertical gap={4}>
                        {'最低置信度'}
                        <InputNumber
                          value={active.confidence}
                          onChange={(value) => {
                            if (value === null) return
                            active.confidence = Number(value)
                          }}

                          min={0.001}
                          max={1.0}
                          step={0.01}
                        />
                      </Flex>
                      <Flex component="label" vertical gap={4}>
                        {'推理位置'}
                        <Select
                          aria-label="推理位置"
                          virtual={false}
                          value={active.compute}
                          onChange={(value: string) => {
                            active.compute = value as typeof active.compute
                          }}
                        >
                          <Select.Option value="platform">{'平台推理服务'}</Select.Option>
                          <Select.Option
                            value="device"
                            disabled={Boolean(device && !device.device_inference)}
                          >
                            {' 设备推理服务 '}
                          </Select.Option>
                        </Select>
                      </Flex>
                    </>
                  ) : null}
                  {active.kind === 'kit' && (
                    <>
                      <Flex vertical gap={6}>
                        <Flex justify="space-between" align="center">
                          必检零件
                          <Button
                            type="link"
                            size="small"
                            disabled={!nodeModel}
                            onClick={() => {
                              active.parts = (nodeModel?.classes ?? []).map(
                                (category) =>
                                  active.parts.find((p) => p.category === category) ?? {
                                    category,
                                    expected: 1,
                                  },
                              )
                            }}
                          >
                            选择全部
                          </Button>
                        </Flex>
                        <Select
                          mode="multiple"
                          aria-label="必检零件"
                          disabled={!nodeModel}
                          maxTagCount="responsive"
                          placeholder={nodeModel ? '选择类别' : '先连接目标检测并选择模型'}
                          options={nodeModel?.classes.map((value) => ({ label: value, value }))}
                          value={active.parts.map((p) => p.category)}
                          onChange={(values: string[]) => {
                            active.parts = values.map(
                              (category) =>
                                active.parts.find((p) => p.category === category) ?? {
                                  category,
                                  expected: 1,
                                },
                            )
                          }}
                        />
                      </Flex>
                      {active.parts.length > 0 && (
                        <Flex vertical gap={6}>
                          <Typography.Text type="secondary">每类至少需要的数量</Typography.Text>
                          {active.parts.map((p) => (
                            <Flex key={p.category} align="center" justify="space-between" gap={8}>
                              <Typography.Text ellipsis title={p.category}>
                                {p.category}
                              </Typography.Text>
                              <InputNumber
                                style={{ width: 78, flexShrink: 0 }}
                                aria-label={p.category + '必需数量'}
                                min={1}
                                max={1000}
                                precision={0}
                                value={p.expected}
                                onChange={(v) => {
                                  if (v != null) p.expected = v
                                }}
                              />
                            </Flex>
                          ))}
                        </Flex>
                      )}
                      <Typography.Text type="secondary">
                        {draft.definition.mode === 'continuous'
                          ? '每类取本件单帧出现的最大数量，遮挡后保留。'
                          : '所有必检类别须在当前帧达到所需数量。'}
                      </Typography.Text>
                    </>
                  )}
                  {active.kind === 'count' ? (
                    <>
                      <Flex component="label" vertical gap={4}>
                        {'目标类别'}
                        <Select
                          aria-label="目标类别"
                          virtual={false}
                          value={active.category}
                          onChange={(value: string) => {
                            active.category = value
                          }}
                        >
                          <Select.Option value="">
                            {nodeModel ? '选择目标类别' : '先连接已选模型的目标检测节点'}
                          </Select.Option>
                          {(nodeModel?.classes ?? []).map((c) => (
                            <Select.Option key={c} value={c}>
                              {c}
                            </Select.Option>
                          ))}
                        </Select>
                      </Flex>
                      <Flex component="label" vertical gap={4}>
                        {'区域名称'}
                        <Input
                          value={active.region}
                          onChange={(event) => {
                            active.region = event.currentTarget.value.trim()
                          }}
                          maxLength={80}
                          placeholder="留空检查全画面"
                        />
                      </Flex>
                      <div className="inspection-pair">
                        <Flex component="label" vertical gap={4}>
                          {'数量条件'}
                          <Select
                            aria-label="数量条件"
                            virtual={false}
                            value={active.operator}
                            onChange={(value: string) => {
                              active.operator = value as typeof active.operator
                            }}
                          >
                            {entries(operators ?? {}).map(([k, op]) => (
                              <Select.Option key={k} value={k}>
                                {op}
                              </Select.Option>
                            ))}
                          </Select>
                        </Flex>
                        <Flex component="label" vertical gap={4}>
                          {'期望数量'}
                          <InputNumber
                            value={active.expected}
                            onChange={(value) => {
                              if (value === null) return
                              active.expected = Number(value)
                            }}

                            min={0.0}
                            max={1000.0}
                            step={1.0}
                          />
                        </Flex>
                      </div>
                    </>
                  ) : null}
                  {active.kind === 'reference' ? (
                    <>
                      <Button
                        onClick={() => {
                          bindings.panel.value = 'sample'
                        }}
                      >
                        {active.sample ? (
                          <img
                            src={'data:image/png;base64,' + active.sample.thumbnail}
                            alt="已保存的基准区域"
                          />
                        ) : (
                          <ImagePlus size={20} />
                        )}
                        <span>{active.sample ? '重新标定基准样图' : '标定合格样图'}</span>
                        <ChevronRight size={14} />
                      </Button>
                      <Flex component="label" vertical gap={4}>
                        {'最低相似度（%）'}
                        <InputNumber
                          value={active.min_similarity}
                          onChange={(value) => {
                            if (value === null) return
                            active.min_similarity = Number(value)
                          }}

                          min={50.0}
                          max={100.0}
                        />
                      </Flex>
                      <Flex component="label" vertical gap={4}>
                        {'允许偏移（%）'}
                        <InputNumber
                          value={active.max_shift}
                          onChange={(value) => {
                            if (value === null) return
                            active.max_shift = Number(value)
                          }}

                          min={0.0}
                          max={40.0}
                        />
                      </Flex>
                      <p>{'横向按基准框宽、纵向按框高计算。'}</p>
                    </>
                  ) : null}
                  {active.kind === 'input' ? (
                    <p>
                      {draft.definition.mode === 'single'
                        ? '每次检测读取上位机传图或摄像头最新帧。'
                        : '上位机开始时建件，持续采样，结束时返回工件结果。'}
                    </p>
                  ) : null}
                  {active.kind === 'hold' ? (
                    <p>{' 首次通过时保留证据，直到本件结束。下一件重新判断。 '}</p>
                  ) : null}
                  {active.kind === 'all' || active.kind === 'any' || active.kind === 'output' ? (
                    <p>
                      {active.kind === 'any'
                        ? '有一路通过即通过。'
                        : '所有接入的判断都通过时返回合格。'}
                    </p>
                  ) : null}
                  {result ? (
                    <div>
                      <Typography.Title level={5} style={{ marginBlock: 0 }}>
                        {'最近试运行'}
                      </Typography.Title>
                      {currentResult ? (
                        <>
                          <b>
                            {currentResult.passed ? '通过' : '未通过'}
                            {' · 第 '}
                            {currentResult.frame}
                            {' 帧'}
                          </b>
                          {(currentResult.observations ?? []).map((o) => (
                            <p key={o.reason}>{observationText(o)}</p>
                          ))}
                        </>
                      ) : active.kind === 'detect' ? (
                        <span>
                          {detectedCount}
                          {' 个检测框'}
                        </span>
                      ) : (
                        <span>
                          {'输入第 '}
                          {result.frame}
                          {' 帧'}
                        </span>
                      )}
                    </div>
                  ) : null}
                  <Button danger onClick={remove}>
                    <Trash2 size={14} />
                    {'删除节点'}
                  </Button>
                </>
              ) : (
                <>
                  <Flex align="center" gap={8}>
                    <span data-color="blue">
                      <WorkflowIcon size={19} />
                    </span>
                    <b>{'检测流程'}</b>
                  </Flex>
                  <Flex component="label" vertical gap={4}>
                    {'触发方式'}
                    <Select
                      aria-label="触发方式"
                      virtual={false}
                      value={draft.definition.mode}
                      onChange={(value: string) => {
                        draft.definition.mode = value as typeof draft.definition.mode
                      }}
                    >
                      {entries(modes ?? {}).map(([k, m]) => (
                        <Select.Option key={k} value={k}>
                          {m}
                        </Select.Option>
                      ))}
                    </Select>
                  </Flex>
                  {device ? (
                    <>
                      <Flex component="label" vertical gap={4}>
                        {'摄像头'}
                        <Select
                          aria-label="摄像头"
                          virtual={false}
                          value={draft.camera_id}
                          onChange={(value: string) => {
                            draft.camera_id = value
                            changeCamera()
                          }}
                        >
                          {(device.cameras ?? []).map((c) => (
                            <Select.Option key={c.id} value={c.id}>
                              {c.name}
                            </Select.Option>
                          ))}
                        </Select>
                      </Flex>
                      <Flex component="label" vertical gap={4}>
                        {'使用模板'}
                        <Select
                          aria-label="使用模板"
                          virtual={false}
                          value={choice}
                          onChange={(value: string) => {
                            bindings.choice.value = value
                            chooseTemplate()
                          }}
                        >
                          <Select.Option value="">{draft.definition.name}</Select.Option>
                          <Select.OptGroup label="工作空间模板">
                            {(directory.templates ?? []).map((t) => (
                              <Select.Option key={t.id} value={t.id}>
                                {t.definition.name}
                              </Select.Option>
                            ))}
                          </Select.OptGroup>
                          <Select.OptGroup label="内置模板">
                            {(presets ?? []).map((p) => (
                              <Select.Option key={p.key} value={p.key}>
                                {p.name}
                              </Select.Option>
                            ))}
                          </Select.OptGroup>
                        </Select>
                      </Flex>
                      {draft.definition.mode === 'continuous' ? (
                        <Flex component="label" vertical gap={4}>
                          {'采样帧率（帧/秒）'}
                          <InputNumber
                            value={draft.sample_fps}
                            onChange={(value) => {
                              if (value === null) return
                              draft.sample_fps = Number(value)
                            }}

                            min={0.1}
                            max={30.0}
                            step={0.1}
                          />
                        </Flex>
                      ) : null}
                    </>
                  ) : null}
                  <p>{'点击画布节点可配置参数。将端口拖到空白处，可以接入下一步。'}</p>
                </>
              )}
            </Card>
          </div>
          {panel === 'sample' && active?.kind === 'reference' ? (
            <ReferenceCalibration
              base={base}
              sample={active.sample}
              camera={draft.camera_id}
              device={device}
              onConfirm={(sample) => {
                active.sample = sample
                bindings.panel.value = ''
              }}
              onClose={() => {
                bindings.panel.value = ''
              }}
            />
          ) : null}
          {panel === 'trial' ? (
            <AppDialog
              title="工作流试运行"
              width="min(95vw, calc(105dvh + 430px), 1680px)"
              busy={testing}
              onClose={() => {
                bindings.panel.value = ''
              }}
            >
              <Flex vertical gap="middle">
                {!device && deviceCompute ? (
                  <Flex component="label" vertical gap={4}>
                    {'试运行设备'}
                    <Select
                      aria-label="试运行设备"
                      virtual={false}
                      value={previewDevice}
                      onChange={(value: string) => {
                        bindings.previewDevice.value = value
                      }}
                    >
                      <Select.Option value="">{'选择设备推理服务'}</Select.Option>
                      {(directory.devices.filter((d) => d.device_inference) ?? []).map((d) => (
                        <Select.Option key={d.id} value={d.id}>
                          {d.name}
                        </Select.Option>
                      ))}
                    </Select>
                  </Flex>
                ) : null}
                <TrialPanel
                  models={directory.models}
                  base={base}
                  definition={draft.definition}
                  regions={draft.regions}
                  camera={draft.camera_id}
                  device={trialDevice}
                  fps={draft.sample_fps}
                  onRegions={(event) => {
                    draft.regions = event
                  }}
                  onBusy={(event) => {
                    bindings.testing.value = event
                  }}
                  onResult={(event) => {
                    bindings.result.value = event
                  }}
                />
              </Flex>
            </AppDialog>
          ) : null}
        </div>
      </>
    )
  }
})
