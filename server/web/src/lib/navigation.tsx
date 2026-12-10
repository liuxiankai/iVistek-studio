import { observable, runInAction } from 'mobx'
import type { AnchorHTMLAttributes, MouseEvent, ReactNode } from 'react'
import { createBrowserRouter, matchPath } from 'react-router-dom'
import { projectPageTitle, projectSection } from '../features/projects/sections'
import { onDispose } from './viewModel'
const titles: Record<string, string> = {
  '/projects': '项目管理',
  '/workspace': '工作空间',
  '/inspection/templates': '检测模板',
  '/inspection/devices': '设备管理',
  '/assistant': 'AI 助手',
  '/system/settings': '系统设置',
  '/system/storage': '存储管理',
  '/system': '运行状态',
}
type Destination =
  | string
  | { path?: string; query?: Record<string, string | number | undefined | null>; hash?: string }
function href(to: Destination): string {
  if (typeof to === 'string') return to
  const search = new URLSearchParams()
  for (const [k, v] of Object.entries(to.query ?? {})) if (v != null) search.set(k, String(v))
  return (to.path ?? location.pathname) + (search.size ? '?' + search : '') + (to.hash ?? '')
}
function resolve(to: Destination) {
  const url = new URL(href(to), location.origin)
  const path = url.pathname
  const params: { projectId?: string; tab?: string } =
    matchPath('/projects/:projectId/:tab?', path)?.params ?? {}
  const record = params.projectId ? (params.tab === 'annotate' ? 'annotation' : 'project') : path
  return {
    path,
    fullPath: path + url.search + url.hash,
    params,
    query: Object.fromEntries(url.searchParams) as Record<string, string | undefined>,
    record,
    meta: { title: params.projectId ? projectPageTitle(params.tab ?? 'images') : titles[path] },
  }
}
type Route = ReturnType<typeof resolve>
type Guard = (to: Route, from: Route) => boolean | void | Promise<boolean | void>
const leave = new Set<Guard>(),
  update = new Set<Guard>()
const route = observable.object(resolve(location.href))
export const activeRoute = () => route
export function beforeLeave(fn: Guard) {
  leave.add(fn)
  onDispose(() => leave.delete(fn))
}
export function beforeUpdate(fn: Guard) {
  update.add(fn)
  onDispose(() => update.delete(fn))
}
let router: ReturnType<typeof createBrowserRouter>
function canonical(to: Route) {
  if (to.params.projectId) {
    const tab = to.params.tab
    if (tab === 'devices' || tab === 'templates')
      return href({
        path: '/inspection/' + tab,
        query: to.query,
        hash: new URL(to.fullPath, location.origin).hash,
      })
    if (tab === 'assistant')
      return href({ path: '/assistant', query: { ...to.query, project: to.params.projectId } })
    if (tab && !projectSection(tab) && !['annotate', 'settings'].includes(tab)) return '/projects'
  } else if (!titles[to.path]) return '/projects'
  return to.fullPath
}
export function createNavigation(element: ReactNode) {
  const initial = canonical(route)
  if (initial !== route.fullPath) {
    history.replaceState(history.state, '', initial)
    Object.assign(route, resolve(initial))
  }
  router = createBrowserRouter([{ path: '*', element }])
  let prev = route.fullPath,
    guarding: object | undefined
  router.getBlocker('edit', ({ currentLocation, nextLocation }) => {
    const next = resolve(nextLocation.pathname + nextLocation.search)
    return (
      (next.record === route.record && next.params.projectId === route.params.projectId
        ? update
        : leave
      ).size > 0 && currentLocation.key !== nextLocation.key
    )
  })
  router.subscribe((state) => {
    const block = state.blockers.get('edit')
    if (block?.state === 'blocked') {
      if (guarding !== block) {
        guarding = block
        const next = resolve(block.location.pathname + block.location.search + block.location.hash)
        const guards = Array.from(
          next.record === route.record && next.params.projectId === route.params.projectId
            ? update
            : leave,
        )
        void (async () => {
          for (const guard of guards)
            if ((await guard(next, route)) === false) {
              if (guarding === block) block.reset()
              return
            }
          if (guarding === block) block.proceed()
        })()
      }
      return
    }
    guarding = undefined
    const next = resolve(state.location.pathname + state.location.search + state.location.hash)
    if (prev !== next.fullPath) {
      if (state.historyAction === 'PUSH') history.replaceState({ ...history.state, back: prev }, '')
      prev = next.fullPath
      runInAction(() => Object.assign(route, next))
      document.title = next.meta.title + ' · iVistek Studio'
      if (state.historyAction !== 'POP') window.scrollTo(0, 0)
    }
  })
  document.title = route.meta.title + ' · iVistek Studio'
  return router
}
export const navigationService = () => ({
  push: (to: Destination) => router.navigate(canonical(resolve(to))),
  replace: (to: Destination) => router.navigate(canonical(resolve(to)), { replace: true }),
  back: () => router.navigate(-1),
  resolve,
})
type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'children' | 'href'> & {
  to: Destination
  children?: ReactNode | ((p: { href: string; navigate: (e?: MouseEvent) => void }) => ReactNode)
}
export function RouteLink({ to, children, onClick, ...rest }: LinkProps) {
  const url = href(to)
  const navigate = (e?: MouseEvent) => {
    if (e && (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0)) return
    e?.preventDefault()
    void navigationService().push(to)
  }
  return typeof children === 'function' ? (
    children({ href: url, navigate })
  ) : (
    <a
      href={url}
      {...rest}
      onClick={(e) => {
        onClick?.(e)
        if (!e.defaultPrevented) navigate(e)
      }}
    >
      {children}
    </a>
  )
}
