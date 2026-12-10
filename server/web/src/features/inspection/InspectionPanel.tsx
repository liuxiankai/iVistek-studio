import { Alert, Space, Skeleton, Input } from 'antd'
import { Flex, Typography, Button } from 'antd'
import {
  ChevronRight,
  ClipboardList,
  Copy,
  Download,
  Layers,
  Monitor,
  Plus,
  RefreshCw,
} from 'lucide-react'
import AppDialog from '../../components/AppDialog'
import { ActionButton, useNotices } from '../../components/controls'
import { message, request } from '../../lib/http'
import { activeRoute, navigationService, RouteLink } from '../../lib/navigation'
import { afterMount, derive, onDispose, state, view } from '../../lib/viewModel'
import { manager } from '../accounts/session'
import ApplicationResults from './ApplicationResults'
import DeviceDirectory from './DeviceDirectory'
import TemplateLibrary from './TemplateLibrary'
import WorkflowEditor from './WorkflowEditor'
import {
  type Application,
  type Definition,
  type Device,
  type Directory,
  modes,
  presets,
  type Template,
} from './types'
import { blankWorkflow, presetWorkflow } from './workflow'

const deviceArchive = Object.values(
  import.meta.glob<string>('./downloads/ivistek-device-windows-x64.zip', {
    eager: true,
    import: 'default',
    query: '?url',
  }),
)[0]

type Props = { devices: boolean } & {}
export default view<Props>((props) => {
  const base = '/inspection'
  const directory = state<Directory>({ models: [], templates: [], devices: [] }),
    loading = state(true),
    error = state(''),
    busy = state(false),
    notes = useNotices()
  const selected = state(''),
    device = derive(() => directory.value.devices.find((d) => d.id === selected.value))
  const editor = state<{
    definition: Definition
    device?: Device
    template?: Template
    application?: Application
  }>()
  const dialog = state<'' | 'device' | 'camera' | 'token'>(''),
    name = state(''),
    source = state(''),
    credential = state({ id: '', token: '', rpc_url: '' }),
    dialogError = state('')
  const route = activeRoute(),
    router = navigationService()
  const choosing = state<'template' | 'device'>()
  const forDevice = state<Template>()
  const pendingTemplate = derive(() =>
    directory.value.templates.find((t) => t.id === route.query.template),
  )
  const publishedApp = state<Application>()
  const releaseAction = state<'publish' | 'withdraw'>('publish')
  const resultApp = state<Application>()
  let timer: ReturnType<typeof setInterval> | undefined,
    fetchCount = 0
  async function load(quiet = false) {
    const seq = ++fetchCount
    if (!quiet) loading.value = true
    try {
      const result = await request<Directory>(base)
      if (seq !== fetchCount) return
      directory.value = result
      error.value = ''
      if (!result.devices.some((d) => d.id === selected.value))
        selected.value =
          result.devices.find((d) => d.id === route.query.device)?.id || result.devices[0]?.id || ''
    } catch (e) {
      if (seq === fetchCount) error.value = message(e)
    } finally {
      if (seq === fetchCount) loading.value = false
    }
  }
  afterMount(() => {
    void load()
    if (props.devices)
      timer = setInterval(() => {
        if (!document.hidden && !editor.value && !dialog.value && !busy.value) void load(true)
      }, 6000)
  })
  onDispose(() => {
    clearInterval(timer)
    fetchCount++
  })
  function start(kind: 'device' | 'camera') {
    dialogError.value = ''
    name.value = ''
    source.value = ''
    dialog.value = kind
  }
  function clearDialog() {
    dialog.value = ''
    credential.value = { id: '', token: '', rpc_url: '' }
  }
  async function submit() {
    if (busy.value) return
    busy.value = true
    dialogError.value = ''
    try {
      if (dialog.value === 'device') {
        credential.value = await request(base + '/devices', {
          method: 'POST',
          body: JSON.stringify({ name: name.value }),
        })
        selected.value = credential.value.id
        dialog.value = 'token'
      } else if (device.value) {
        await request(base + '/devices/' + device.value.id + '/cameras', {
          method: 'POST',
          body: JSON.stringify({ name: name.value, source: source.value }),
        })
        clearDialog()
        notes.success('摄像头已绑定')
      }
      await load(true)
    } catch (e) {
      dialogError.value = message(e)
    } finally {
      busy.value = false
    }
  }
  function configure(definition: Definition, target?: Device, application?: Application) {
    if (!target) return
    editor.value = { definition, device: target, application }
    choosing.value = undefined
  }
  function newApp() {
    if (pendingTemplate.value) configure(pendingTemplate.value.definition, device.value)
    else choosing.value = 'template'
  }
  function applyTemplate(template: Template) {
    forDevice.value = template
    if (directory.value.devices.length === 1 && directory.value.devices[0].cameras.length) {
      configure(template.definition, directory.value.devices[0])
    } else choosing.value = 'device'
  }
  function editorSaved() {
    const target = editor.value?.device
    editor.value = undefined
    if (target && (!props.devices || pendingTemplate.value)) {
      void router.push({ path: '/inspection/devices', query: { device: target.id } })
    }
    void load(true)
  }
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value)
      notes.success('已复制')
    } catch {
      notes.error('请选中输入框中的内容复制')
    }
  }
  function confirmRelease(application: Application, action: 'publish' | 'withdraw') {
    releaseAction.value = action
    publishedApp.value = application
    dialogError.value = ''
  }
  async function publish() {
    const app = publishedApp.value,
      d = device.value
    if (!app || !d) return
    busy.value = true
    dialogError.value = ''
    try {
      const withdrawing = releaseAction.value === 'withdraw'
      await request(base + '/devices/' + d.id + '/apps/' + app.id + '/' + releaseAction.value, {
        method: 'POST',
        body: JSON.stringify({ revision: withdrawing ? app.published : app.revision }),
      })
      publishedApp.value = undefined
      notes.success(withdrawing ? '已撤回发布' : '版本已发布')
      await load(true)
    } catch (e) {
      dialogError.value = message(e)
    } finally {
      busy.value = false
    }
  }
  const bindings = {
    editor,
    directory,
    loading,
    manager,
    device,
    error,
    pendingTemplate,
    name,
    selected,
    resultApp,
    choosing,
    forDevice,
    dialog,
    busy,
    credential,
    source,
    dialogError,
    publishedApp,
    releaseAction,
  }
  return () => {
    const editor = bindings.editor.value
    const directory = bindings.directory.value
    const loading = bindings.loading.value
    const manager = bindings.manager.value
    const device = bindings.device.value
    const error = bindings.error.value

    const pendingTemplate = bindings.pendingTemplate.value
    const name = bindings.name.value

    const resultApp = bindings.resultApp.value
    const choosing = bindings.choosing.value

    const forDevice = bindings.forDevice.value
    const dialog = bindings.dialog.value
    const busy = bindings.busy.value
    const credential = bindings.credential.value
    const connectionCode = [credential.rpc_url, credential.id, credential.token].join('|')
    const source = bindings.source.value
    const dialogError = bindings.dialogError.value
    const publishedApp = bindings.publishedApp.value
    const releaseAction = bindings.releaseAction.value
    const { devices } = props
    return (
      <>
        <Flex vertical gap="middle">
          {editor ? (
            <WorkflowEditor
              base={base}
              directory={directory}
              {...editor}
              onClose={() => {
                bindings.editor.value = undefined
              }}
              onSaved={editorSaved}
            />
          ) : (
            <>
              <Flex align="center" justify="space-between" wrap gap="middle">
                <div>
                  <Typography.Title level={2} style={{ marginBlock: 0 }}>
                    {devices ? '设备管理' : '检测模板'}
                  </Typography.Title>
                  <Typography.Text type="secondary">
                    {devices
                      ? '选择现场设备，管理摄像头和已部署的应用。'
                      : '组合检测步骤，将保存的工作流用于现场设备。'}
                  </Typography.Text>
                </div>
                {devices ? (
                  <Flex wrap gap="small" align="center">
                    <Button
                      href={deviceArchive}
                      download="ivistek-device-windows-x64.zip"
                      disabled={!deviceArchive}
                      title={
                        deviceArchive
                          ? '下载 Windows x64 设备端程序和配置说明'
                          : '当前版本尚未提供 Windows x64 设备端程序包'
                      }
                      icon={<Download size={16} />}
                    >
                      下载设备端（Windows x64）
                    </Button>
                    <ActionButton
                      aria-label="刷新设备状态"
                      disabled={loading}
                      onClick={() => {
                        load(true)
                      }}
                    >
                      <RefreshCw size={16} />
                    </ActionButton>
                    {manager ? (
                      <ActionButton
                        type="primary"
                        onClick={() => {
                          start('device')
                        }}
                      >
                        <Plus size={16} />
                        {'登记设备'}
                      </ActionButton>
                    ) : null}
                  </Flex>
                ) : (
                  <ActionButton
                    type="primary"
                    disabled={loading || !!error}
                    onClick={() => {
                      bindings.editor.value = { definition: blankWorkflow() }
                    }}
                  >
                    <Plus size={16} />
                    {'新建模板'}
                  </ActionButton>
                )}
              </Flex>
              {error ? (
                <Alert
                  type="error"
                  showIcon
                  title={error}
                  action={
                    <Button size="small" onClick={() => load()}>
                      重试
                    </Button>
                  }
                />
              ) : loading ? (
                <Skeleton active paragraph={{ rows: 4 }} />
              ) : !devices ? (
                <TemplateLibrary
                  templates={directory.templates}
                  onPreset={(event) => {
                    bindings.editor.value = { definition: presetWorkflow(event, directory.models) }
                  }}
                  onEdit={(event) => {
                    bindings.editor.value = { definition: event.definition, template: event }
                  }}
                  onApply={applyTemplate}
                />
              ) : (
                <>
                  {pendingTemplate ? (
                    <div>
                      <ClipboardList size={16} />
                      {'为「'}
                      {pendingTemplate.definition.name}
                      {'」选择设备，绑定摄像头后即可创建应用。 '}
                    </div>
                  ) : null}
                  <DeviceDirectory
                    device={device}
                    devices={directory.devices}
                    onSelect={(event) => {
                      bindings.selected.value = event
                    }}
                    onCamera={() => {
                      start('camera')
                    }}
                    onCreate={newApp}
                    onEdit={(event) => {
                      configure(event.draft.definition, device, event)
                    }}
                    onResults={(event) => {
                      bindings.resultApp.value = event
                    }}
                    onRelease={confirmRelease}
                  />
                </>
              )}
            </>
          )}
          {choosing ? (
            <AppDialog
              title={choosing === 'template' ? '选择检测模板' : '选择目标设备'}
              onClose={() => {
                bindings.choosing.value = undefined
              }}
            >
              <Flex vertical gap="middle">
                {choosing === 'template' ? (
                  <>
                    {directory.templates.length ? (
                      <Typography.Title level={5} style={{ marginBlock: 0 }}>
                        {'工作空间模板'}
                      </Typography.Title>
                    ) : null}
                    {(directory.templates ?? []).map((t) => (
                      <Button
                        className="inspection-option"
                        key={t.id}
                        onClick={() => {
                          configure(t.definition, device)
                        }}
                      >
                        <ClipboardList size={17} />
                        <span>
                          <b>{t.definition.name}</b>
                          <Typography.Text type="secondary">
                            {'v'}
                            {t.revision}
                            {' · '}
                            {modes[t.definition.mode]}
                          </Typography.Text>
                        </span>
                        <ChevronRight size={15} />
                      </Button>
                    ))}
                    <Typography.Title level={5} style={{ marginBlock: 0 }}>
                      {'内置模板'}
                    </Typography.Title>
                    {(presets ?? []).map((p) => (
                      <Button
                        className="inspection-option"
                        key={p.key}
                        onClick={() => {
                          configure(presetWorkflow(p.key, directory.models), device)
                        }}
                      >
                        <Layers size={17} />
                        <span>
                          <b>{p.name}</b>
                          <Typography.Text type="secondary">{p.detail}</Typography.Text>
                        </span>
                        <ChevronRight size={15} />
                      </Button>
                    ))}
                  </>
                ) : forDevice ? (
                  <>
                    <p>
                      {forDevice.definition.name}
                      {' · 选择已绑定摄像头的设备'}
                    </p>
                    {(directory.devices ?? []).map((d) => (
                      <Button
                        className="inspection-option"
                        key={d.id}
                        disabled={!d.cameras.length}
                        onClick={() => {
                          configure(forDevice.definition, d)
                        }}
                      >
                        <Monitor size={17} />
                        <span>
                          <b>{d.name}</b>
                          <Typography.Text type="secondary">
                            {d.cameras.length ? d.cameras.length + ' 个摄像头' : '尚未绑定摄像头'}
                          </Typography.Text>
                        </span>
                        <ChevronRight size={15} />
                      </Button>
                    ))}
                    <RouteLink
                      to={{ path: '/inspection/devices', query: { template: forDevice.id } }}
                    >
                      {'前往设备管理'}
                      <ChevronRight size={14} />
                    </RouteLink>
                  </>
                ) : null}
              </Flex>
            </AppDialog>
          ) : null}
          {dialog ? (
            <AppDialog
              title={
                dialog === 'device' ? '登记设备' : dialog === 'camera' ? '绑定摄像头' : '连接设备端'
              }
              busy={busy}
              onClose={clearDialog}
            >
              <Flex vertical gap="middle">
                {dialog === 'token' ? (
                  <>
                    <Typography.Paragraph>
                      在工控机解压设备端，双击 ivistek-device.exe，粘贴连接码后点击「连接平台」。
                      连接码仅在登记时显示，请妥善保管。
                    </Typography.Paragraph>
                    <Space.Compact block>
                      <Input.Password readOnly value={connectionCode} aria-label="设备连接码" />
                      <Button icon={<Copy size={14} />} onClick={() => void copy(connectionCode)}>
                        复制连接码
                      </Button>
                    </Space.Compact>
                    <ActionButton type="primary" onClick={clearDialog}>
                      {'完成'}
                    </ActionButton>
                  </>
                ) : (
                  <Flex
                    component="form"
                    vertical
                    gap="middle"
                    onSubmit={(event) => {
                      event.preventDefault()
                      submit()
                    }}
                  >
                    <Flex component="label" vertical gap={4}>
                      {dialog === 'device' ? '设备名称' : '摄像头名称'}
                      <Input
                        value={name}
                        onChange={(event) => {
                          bindings.name.value = event.currentTarget.value
                        }}
                        required
                        maxLength={80}
                      />
                    </Flex>
                    {dialog === 'camera' ? (
                      <Flex component="label" vertical gap={4}>
                        {'设备端视频源'}
                        <Input
                          value={source}
                          onChange={(event) => {
                            bindings.source.value = event.currentTarget.value
                          }}
                          required
                          placeholder="USB 序号，例如 0，或 rtsp:// 地址"
                          maxLength={1024}
                        />
                      </Flex>
                    ) : null}
                    {dialogError ? <p>{dialogError}</p> : null}
                    <ActionButton type="primary" attrType="submit" loading={busy}>
                      {dialog === 'device' ? '生成设备凭据' : '绑定摄像头'}
                    </ActionButton>
                  </Flex>
                )}
              </Flex>
            </AppDialog>
          ) : null}
          {resultApp ? (
            <ApplicationResults
              base={base}
              application={resultApp}
              onClose={() => {
                bindings.resultApp.value = undefined
              }}
            />
          ) : null}
          {publishedApp ? (
            <AppDialog
              title={releaseAction === 'withdraw' ? '撤回发布' : '发布到设备'}
              busy={busy}
              onClose={() => {
                bindings.publishedApp.value = undefined
              }}
            >
              <Flex vertical gap="middle">
                {releaseAction === 'withdraw' ? (
                  <p>
                    {' 撤回「'}
                    {device?.name}
                    {'」上的「'}
                    {publishedApp.draft.name}
                    {'」v'}
                    {publishedApp.published}
                    {' 后，设备将停止接受该应用的新工件。 '}
                  </p>
                ) : (
                  <p>
                    {' 将「'}
                    {publishedApp.draft.name}
                    {'」v'}
                    {publishedApp.revision}
                    {' 发布到「'}
                    {device?.name}
                    {'」。设备接收后，新工件使用此版本。 '}
                  </p>
                )}
                {dialogError ? <p role="alert">{dialogError}</p> : null}
                <ActionButton type="primary" loading={busy} onClick={publish}>
                  {releaseAction === 'withdraw' ? '确认撤回' : '确认发布'}
                </ActionButton>
              </Flex>
            </AppDialog>
          ) : null}
        </Flex>
      </>
    )
  }
})
