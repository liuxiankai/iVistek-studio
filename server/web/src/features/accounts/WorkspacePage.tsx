import { Disclosure } from '../../components/Disclosure'
import { Avatar, Card, Flex, Tag, Typography } from 'antd'
import {
  ActionButton,
  AlertBox,
  DataTable,
  SelectInput,
  TextInput,
} from '../../components/controls'
import { message, request } from '../../lib/http'
import { derive, observe, state, view } from '../../lib/viewModel'
import { manager, type ProjectRole, roles, session, space, type SpaceRole } from './session'
interface Member {
  id: string
  email: string
  role: SpaceRole
  project_role: ProjectRole | null
}
interface Invitation {
  email: string
  project_id: string | null
  expires: number
}
interface Usage {
  projects: { image_bytes: number; model_bytes: number; trainings: number }[]
  events: { email: string; operation: string; resource: string; created_at: string }[]
}
type Props = { project?: string } & {}
export default view<Props>((props) => {
  const base = derive(() => '/account/spaces/' + (space.value?.id ?? ''))
  const email = state(''),
    role = state<ProjectRole>('annotator'),
    spaceName = state(''),
    newSpace = state(false)
  const members = state<Member[]>([]),
    invites = state<Invitation[]>([]),
    usage = state<Usage | null>(null)
  const link = state(''),
    error = state(''),
    busy = state(false)
  const options = (items: (ProjectRole | SpaceRole)[]) =>
    items.map((value) => ({ value, label: roles[value] }))
  let sequence = 0
  async function load() {
    const n = ++sequence
    error.value = ''
    link.value = ''
    if (!space.value || (!props.project && !manager.value)) return
    try {
      const data = await request<{ items: Member[]; invites: Invitation[] }>(
        base.value + '/members' + (props.project ? '?project=' + props.project : ''),
      )
      if (n !== sequence) return
      members.value = data.items
      invites.value = data.invites
      if (!props.project) usage.value = await request<Usage>(base.value + '/usage')
    } catch (e) {
      if (n === sequence) error.value = message(e)
    }
  }
  observe([() => props.project, base], load, { immediate: true })
  async function act(path: string, method: string, body?: object) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      const res = await request<{ token?: string }>(path, {
        method,
        body: body ? JSON.stringify(body) : undefined,
      })
      if (path === '/account/spaces') {
        location.replace('/workspace')
        return
      }
      await load()
      if (res.token) {
        link.value = location.origin + '/workspace#invite=' + res.token
        email.value = ''
      }
    } catch (e) {
      error.value = message(e)
    } finally {
      busy.value = false
    }
  }
  function changeRole(m: Member, value: string) {
    if (
      value === 'owner' &&
      !window.confirm(
        '将工作空间所有权转交给 ' +
          m.email +
          (space.value?.id === 'default'
            ? '？平台管理权限也将转交，你的角色将变为管理员。'
            : '？你的角色将变为管理员。'),
      )
    )
      return
    void act(base.value + '/members/' + m.id, 'PUT', { role: value }).then(() => {
      if (!error.value && value === 'owner') location.reload()
    })
  }
  function remove(m: Member) {
    if (window.confirm('从工作空间移除 ' + m.email + '？'))
      void act(base.value + '/members/' + m.id, 'DELETE')
  }
  const totalBytes = derive(
    () => usage.value?.projects.reduce((s, p) => s + p.image_bytes + p.model_bytes, 0) ?? 0,
  )
  async function copy() {
    try {
      await navigator.clipboard.writeText(link.value)
    } catch {
      error.value = '请选中并复制邀请链接。'
    }
  }
  const bindings = {
    space,
    session,
    role,
    newSpace,
    spaceName,
    busy,
    error,
    manager,
    base,
    email,
    invites,
    link,
    members,
    usage,
    totalBytes,
  }
  return () => {
    const space = bindings.space.value
    const session = bindings.session.value

    const role = bindings.role.value
    const newSpace = bindings.newSpace.value
    const spaceName = bindings.spaceName.value
    const busy = bindings.busy.value
    const error = bindings.error.value
    const manager = bindings.manager.value
    const base = bindings.base.value
    const email = bindings.email.value
    const invites = bindings.invites.value
    const link = bindings.link.value
    const members = bindings.members.value
    const usage = bindings.usage.value
    const totalBytes = bindings.totalBytes.value
    const { project } = props
    return (
      <>
        <Card
          size={project ? 'default' : 'small'}
          title={project ? '项目成员' : undefined}
          styles={
            project
              ? { body: { display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 } }
              : undefined
          }
        >
          {!project && (
            <Flex align="center" justify="space-between" wrap gap="middle">
              <div>
                <Typography.Title level={4} style={{ marginBlock: 0 }}>
                  {project ? '项目成员' : space?.name || '工作空间'}
                </Typography.Title>
                {!project ? (
                  <p>
                    {session.user}
                    {' · '}
                    {space ? roles[space.role] : '暂无可访问的空间'}
                  </p>
                ) : null}
              </div>
              {!project && space?.role === 'owner' ? (
                <ActionButton
                  onClick={() => {
                    bindings.newSpace.value = !newSpace
                  }}
                >
                  {'创建工作空间'}
                </ActionButton>
              ) : null}
            </Flex>
          )}
          {newSpace ? (
            <form
              onSubmit={(event) => {
                event.preventDefault()
                act('/account/spaces', 'POST', { name: spaceName })
              }}
            >
              <TextInput
                value={spaceName}
                onUpdateValue={(value) => {
                  bindings.spaceName.value = value
                }}
                placeholder="新工作空间名称"
                aria-label="新工作空间名称"
                maxLength={80}
              />
              <ActionButton attrType="submit" disabled={busy || !spaceName.trim()}>
                {'创建并切换'}
              </ActionButton>
            </form>
          ) : null}
          {error ? (
            <AlertBox type="error" role="alert">
              {error}
            </AlertBox>
          ) : null}
          {project || manager ? (
            <>
              <Flex
                component="form"
                wrap
                align="end"
                gap="small"
                onSubmit={(event) => {
                  event.preventDefault()
                  act(base + '/invites', 'POST', {
                    email,
                    project_id: project ?? null,
                    project_role: role,
                  })
                }}
              >
                <Flex component="label" vertical gap={4} style={{ flex: '2 1 210px', minWidth: 0 }}>
                  <Typography.Text>受邀邮箱</Typography.Text>
                  <TextInput
                    value={email}
                    onUpdateValue={(value) => {
                      bindings.email.value = value
                    }}
                    placeholder="受邀邮箱"
                    aria-label="受邀邮箱"
                    inputProps={{ type: 'email', required: true }}
                  />
                </Flex>
                {project ? (
                  <Flex
                    component="label"
                    vertical
                    gap={4}
                    style={{ flex: '1 1 125px', minWidth: 0 }}
                  >
                    <Typography.Text>项目角色</Typography.Text>
                    <SelectInput
                      value={role}
                      onUpdateValue={(value) => {
                        bindings.role.value = value
                      }}
                      aria-label="邀请角色"
                      options={options(['lead', 'engineer', 'annotator', 'viewer'])}
                    />
                  </Flex>
                ) : null}
                <ActionButton type="primary" attrType="submit" disabled={busy || !email.trim()}>
                  {'生成邀请链接'}
                </ActionButton>
              </Flex>
              {link ? (
                <Flex wrap align="end" gap="small">
                  <Flex component="label" vertical gap={4} style={{ flex: '1 1 200px' }}>
                    {'将链接单独发给受邀人，有效期 7 天。'}
                    <TextInput value={link} readOnly aria-label="邀请链接" />
                  </Flex>
                  <ActionButton onClick={copy}>{'复制链接'}</ActionButton>
                </Flex>
              ) : null}
              <DataTable size="small">
                <thead>
                  <tr>
                    <th>{'成员'}</th>
                    <th>{project ? '项目角色' : '空间角色'}</th>
                    {!project && <th>操作</th>}
                  </tr>
                </thead>
                <tbody>
                  {(members ?? []).map((m) => (
                    <tr key={m.id}>
                      <td>
                        <Flex align="center" gap={8}>
                          {project && (
                            <Avatar
                              size="small"
                              style={{
                                flexShrink: 0,
                                background: 'var(--ant-color-primary-bg)',
                                color: 'var(--ant-color-primary)',
                              }}
                            >
                              {m.email.slice(0, 1).toUpperCase()}
                            </Avatar>
                          )}
                          <Typography.Text style={{ overflowWrap: 'anywhere' }}>
                            {m.email}
                          </Typography.Text>
                        </Flex>
                      </td>
                      <td>
                        {project && m.role === 'member' ? (
                          <SelectInput
                            value={m.project_role}
                            options={options(['lead', 'engineer', 'annotator', 'viewer'])}
                            clearable
                            placeholder="未分配"
                            aria-label="项目角色"
                            disabled={busy}
                            onUpdateValue={(v) =>
                              act(base + '/projects/' + project + '/members/' + m.id, 'PUT', {
                                role: v,
                              })
                            }
                          />
                        ) : !project && space?.role === 'owner' && m.id !== session.user_id ? (
                          <SelectInput
                            value={m.role}
                            options={options(['admin', 'member', 'owner'])}
                            disabled={busy}
                            aria-label="空间角色"
                            onUpdateValue={(v) => changeRole(m, v)}
                          />
                        ) : (
                          <Tag>{roles[m.role]}</Tag>
                        )}
                      </td>
                      {!project && (
                        <td>
                          {m.role !== 'owner' &&
                          (space?.role === 'owner' || m.role === 'member') ? (
                            <ActionButton
                              text
                              disabled={busy}
                              onClick={() => {
                                remove(m)
                              }}
                            >
                              {'移除'}
                            </ActionButton>
                          ) : null}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </DataTable>
              {invites.length ? (
                <section>
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'待接受邀请'}
                  </Typography.Title>
                  {(invites ?? []).map((i) => (
                    <Flex
                      align="center"
                      justify="space-between"
                      gap="small"
                      wrap
                      key={i.email + (i.project_id ?? '')}
                    >
                      <span>{i.email}</span>
                      <ActionButton
                        text
                        disabled={busy}
                        onClick={() => {
                          act(
                            base +
                              '/invites?email=' +
                              encodeURIComponent(i.email) +
                              (i.project_id ? '&project=' + i.project_id : ''),
                            'DELETE',
                          )
                        }}
                      >
                        {'撤销邀请'}
                      </ActionButton>
                    </Flex>
                  ))}
                </section>
              ) : null}
              {!project && usage ? (
                <div>
                  <Typography.Title level={5} style={{ marginBlock: 0 }}>
                    {'空间用量'}
                  </Typography.Title>
                  <p>
                    {usage.projects.length}
                    {' 个项目 · 原图和模型 '}
                    {(totalBytes / 1048576).toFixed(1)}
                    {' MB · 训练任务 '}
                    {usage.projects.reduce((s, p) => s + p.trainings, 0)}
                    {' 次 '}
                  </p>
                  {usage.events.length ? (
                    <Disclosure label={<> {'最近操作记录'} </>}>
                      {(usage.events ?? []).map((e, index) => (
                        <p key={index}>
                          {e.created_at}
                          {' UTC · '}
                          {e.email}
                          {' · '}
                          {e.operation}
                          {' · '}
                          {e.resource}
                        </p>
                      ))}
                    </Disclosure>
                  ) : null}
                </div>
              ) : null}
            </>
          ) : null}
        </Card>
      </>
    )
  }
})
