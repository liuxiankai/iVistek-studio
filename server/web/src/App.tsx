import { StudioTheme } from './components/StudioTheme'
import { Button, Dropdown, Select, Flex } from 'antd'
import {
  ProLayout,
  PageContainer,
  DefaultFooter,
  SettingDrawer,
  type ProSettings,
} from '@ant-design/pro-components'
import logo from './assets/brand/ivistek-icon.svg'
import { Suspense } from 'react'
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import LoginPage from './features/accounts/LoginPage'
import { DynamicIcon } from './components/controls'
import { studioMenu } from './components/studioMenu'
import {
  canUseInspection,
  platformAdmin,
  refreshSession,
  session,
  space,
  switchSpace,
} from './features/accounts/session'
import AssistantWidget from './features/assistant/AssistantWidget'
import { assistantWindow } from './features/assistant/state'
import { recentProjects } from './features/projects/navigation'
import { projectPageTitle } from './features/projects/sections'
import { message, request } from './lib/http'
import { RouteLink, activeRoute } from './lib/navigation'
import { afterMount, derive, onDispose, state, view } from './lib/viewModel'
import { RouteBody } from './router'

// Layout defaults follow ant-design/ant-design-pro/config/defaultSettings.ts.
const defaultSettings: Partial<ProSettings> = {
  navTheme: 'light',
  colorPrimary: '#1677ff',
  layout: 'mix',
  contentWidth: 'Fluid',
  fixedHeader: false,
  fixSiderbar: true,
  colorWeak: false,
}
type Props = {} & {}
export default view<Props>(() => {
  const settings = state<Partial<ProSettings>>(defaultSettings)
  const invitation = new URLSearchParams(location.hash.slice(1)).get('invite') ?? ''
  const loaded = state(false),
    accountError = state('')
  function expired() {
    location.reload()
  }
  afterMount(async () => {
    window.addEventListener('ivistek-session-expired', expired)
    await refreshSession()
    loaded.value = true
  })
  onDispose(() => window.removeEventListener('ivistek-session-expired', expired))
  async function changeWorkspace(id: string) {
    try {
      await switchSpace(id)
    } catch (err) {
      accountError.value = message(err)
    }
  }
  async function logout() {
    try {
      await request('/account/logout', { method: 'POST' })
      location.replace('/projects')
    } catch (err) {
      accountError.value = message(err)
    }
  }
  const route = activeRoute()
  const compactViewport = window.matchMedia('(max-width: 1100px)')
  const collapsed = state(compactViewport.matches)
  const resizeNavigation = (event: MediaQueryListEvent) => {
    collapsed.value = event.matches
  }
  afterMount(() => compactViewport.addEventListener('change', resizeNavigation))
  onDispose(() => compactViewport.removeEventListener('change', resizeNavigation))
  const annotating = derive(() => route.path.endsWith('/annotate'))
  const compact = derive(() => collapsed.value || annotating.value)
  const currentProject = derive(() =>
    recentProjects.value.find((p) => p.id === route.params.projectId),
  )
  const currentTab = derive(() =>
    route.path.endsWith('/annotate') ? 'annotate' : String(route.params.tab || 'images'),
  )
  const currentTitle = derive(() =>
    route.params.projectId
      ? projectPageTitle(currentTab.value)
      : String(route.meta.title ?? '工作台'),
  )
  const area = derive(() => {
    if (route.path.startsWith('/inspection/')) return '现场检测'
    return route.path.startsWith('/system') || route.path === '/workspace' ? '系统管理' : '模型开发'
  })
  const bindings = {
    loaded,
    session,
    annotating,
    compact,
    area,
    collapsed,
    currentProject,
    currentTitle,
    accountError,
    platformAdmin,
    canUseInspection,
    space,
  }
  return () => {
    const loaded = bindings.loaded.value
    const session = bindings.session.value

    const annotating = bindings.annotating.value
    const compact = bindings.compact.value
    const area = bindings.area.value

    const collapsed = bindings.collapsed.value
    const currentProject = bindings.currentProject.value
    const currentTitle = bindings.currentTitle.value
    const accountError = bindings.accountError.value
    const platformAdmin = bindings.platformAdmin.value

    const canUseInspection = bindings.canUseInspection.value
    const space = bindings.space.value

    return (
      <StudioTheme settings={settings.value}>
        {!loaded ? (
          <p role="status">{'正在读取登录状态…'}</p>
        ) : !session.user || invitation ? (
          <LoginPage invitation={invitation} />
        ) : (
          <div
            inert={assistantWindow.open && assistantWindow.expanded && route.path !== '/assistant'}
          >
            <ProLayout
              {...settings.value}
              locale="zh-CN"
              title="iVistek Studio"
              logo={logo}
              footerRender={
                annotating || settings.value.footerRender === false
                  ? false
                  : () => <DefaultFooter copyright="iVistek Studio" links={false} />
              }
              location={{ pathname: route.path }}
              pageTitleRender={false}
              contentStyle={annotating ? { padding: 8 } : undefined}
              siderWidth={236}
              disableMobile
              collapsed={compact}
              collapsedButtonRender={false}
              onCollapse={(value) => {
                bindings.collapsed.value = value
              }}
              route={{
                routes: studioMenu(canUseInspection, platformAdmin),
              }}
              menu={{ ...settings.value.menu, locale: false, defaultOpenAll: true }}
              menuProps={route.params.projectId ? { selectedKeys: ['/projects'] } : undefined}
              menuItemRender={(item, dom) =>
                item.path ? (
                  <RouteLink to={item.path} aria-label={String(item.name)}>
                    {dom}
                  </RouteLink>
                ) : (
                  dom
                )
              }
              headerContentRender={() => (
                <Flex align="center" gap="small">
                  {!annotating && (
                    <Button
                      type="text"
                      aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
                      aria-expanded={!collapsed}
                      onClick={() => {
                        bindings.collapsed.value = !collapsed
                      }}
                      icon={
                        <DynamicIcon icon={collapsed ? PanelLeftOpen : PanelLeftClose} size={17} />
                      }
                    />
                  )}
                  {!!session.spaces?.length && (
                    <Select
                      aria-label="切换工作空间"
                      variant="borderless"
                      value={space?.id}
                      options={session.spaces.map((s) => ({ label: s.name, value: s.id }))}
                      onChange={changeWorkspace}
                      popupMatchSelectWidth={false}
                    />
                  )}
                </Flex>
              )}
              actionsRender={() => [
                accountError && (
                  <span key="error" role="alert">
                    {accountError}
                  </span>
                ),
                platformAdmin && <AssistantWidget key="assistant" />,
              ]}
              avatarProps={{
                title: compact ? undefined : session.user,
                children: session.user?.slice(0, 1).toUpperCase(),
                render: (_, avatar) => (
                  <Dropdown
                    trigger={['click']}
                    menu={{
                      items: [
                        {
                          key: 'workspace',
                          label: <RouteLink to="/workspace">工作空间设置</RouteLink>,
                        },
                        { key: 'logout', label: '退出登录', onClick: logout },
                      ],
                    }}
                  >
                    <Button type="text" aria-label="账号菜单">
                      {avatar}
                    </Button>
                  </Dropdown>
                ),
              }}
            >
              <PageContainer
                pageHeaderRender={annotating ? false : undefined}
                title={false}
                breadcrumb={{
                  ...{ 'aria-label': '当前位置' },
                  items: route.params.projectId
                    ? [
                        { title: <RouteLink to="/projects">全部项目</RouteLink> },
                        {
                          title: (
                            <RouteLink to={`/projects/${route.params.projectId}/images`}>
                              {currentProject?.name || '项目'}
                            </RouteLink>
                          ),
                        },
                        { title: currentTitle },
                      ]
                    : [{ title: area }, { title: currentTitle }],
                }}
              >
                <div>
                  <div key={JSON.stringify([route.record, route.params.projectId])}>
                    {platformAdmin ||
                    route.path === '/workspace' ||
                    (canUseInspection && route.path.startsWith('/inspection/')) ||
                    (space && route.path.startsWith('/projects')) ? (
                      <Suspense fallback={<p role="status">正在加载…</p>}>
                        <RouteBody />
                      </Suspense>
                    ) : route.path.startsWith('/inspection/') ? (
                      <p role="alert">{' 当前账号没有此工作空间的现场检测权限。 '}</p>
                    ) : (
                      <RouteLink to="/workspace">{'进入工作空间'}</RouteLink>
                    )}
                  </div>
                </div>
              </PageContainer>
            </ProLayout>
            {import.meta.env.DEV && (
              <SettingDrawer
                disableUrlParams
                enableDarkTheme
                defaultSettings={defaultSettings}
                settings={settings.value}
                onSettingChange={(next) => {
                  settings.value = next
                }}
                drawerProps={{ 'aria-label': '布局设置' }}
              />
            )}
          </div>
        )}
      </StudioTheme>
    )
  }
})
