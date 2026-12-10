import { Tabs, Flex, Button } from 'antd'
import { RouteLink, navigationService } from '../../lib/navigation'
import { projectSection, projectSections } from './sections'

export function ProjectNavigation({
  projectId,
  tab,
  admin,
  lead,
}: {
  projectId: string
  tab: string
  admin: boolean
  lead: boolean
}) {
  const current = projectSection(tab)
  const sections = projectSections.filter(
    (s) => (admin || s.id !== 'ai-tasks') && (lead || s.id !== 'settings'),
  )
  const path = (page: string) => `/projects/${projectId}/${page}`
  return (
    <div>
      <nav aria-label="项目导航">
        <Tabs
          activeKey={current?.id ?? 'settings'}
          tabBarStyle={{ marginBottom: current?.pages.length ? 12 : 0 }}
          tabBarGutter={24}
          onTabClick={(key, event) => {
            if (
              event.defaultPrevented ||
              event.ctrlKey ||
              event.metaKey ||
              event.shiftKey ||
              event.altKey
            )
              return
            const item = sections.find((s) => s.id === key)
            if (item) void navigationService().push(path(item.tab))
          }}
          items={sections.map((s) => ({
            key: s.id,
            icon: <s.icon size={15} />,
            label: (
              <RouteLink style={{ color: 'inherit' }} to={path(s.tab)}>
                {s.name}
              </RouteLink>
            ),
          }))}
        />
      </nav>
      {!!current?.pages.length && (
        <Flex component="nav" aria-label={current.name + '导航'} gap="small" wrap>
          {current.pages.map((p) => (
            <RouteLink key={p.tab} to={path(p.tab)}>
              {({ href, navigate }) => (
                <Button
                  href={href}
                  onClick={navigate}
                  color={p.tab === tab ? 'primary' : 'default'}
                  variant={p.tab === tab ? 'filled' : 'text'}
                  aria-current={p.tab === tab ? 'page' : undefined}
                >
                  {p.name}
                </Button>
              )}
            </RouteLink>
          ))}
        </Flex>
      )}
    </div>
  )
}
