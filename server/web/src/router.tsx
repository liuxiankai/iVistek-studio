import { observer } from 'mobx-react-lite'
import { lazy } from 'react'
import { activeRoute } from './lib/navigation'
const Workspace = lazy(() => import('./features/accounts/WorkspacePage'))
const Projects = lazy(() => import('./features/projects/ProjectList'))
const Project = lazy(() => import('./features/projects/ProjectDetail'))
const Annotate = lazy(() => import('./features/annotations/AnnotationWorkbench'))
const Inspection = lazy(() => import('./features/inspection/InspectionPanel'))
const Assistant = lazy(() => import('./features/assistant/AssistantPage'))
const Settings = lazy(() => import('./features/system/SystemSettings'))
const Storage = lazy(() => import('./features/system/StoragePage'))
const System = lazy(() => import('./features/system/SystemOverview'))
export const RouteBody = observer(function RouteBody() {
  const { path, record } = activeRoute()
  if (record === 'project') return <Project />
  if (record === 'annotation') return <Annotate />
  switch (path) {
    case '/workspace':
      return <Workspace />
    case '/inspection/devices':
    case '/inspection/templates':
      return <Inspection devices={path.endsWith('devices')} />
    case '/assistant':
      return <Assistant />
    case '/system/storage':
      return <Storage />
    case '/system/settings':
      return <Settings />
    case '/system':
      return <System />
    default:
      return <Projects />
  }
})
