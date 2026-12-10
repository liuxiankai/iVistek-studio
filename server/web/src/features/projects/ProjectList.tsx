import { createElement } from 'react'
import { message, request } from '../../lib/http'
import { navigationService } from '../../lib/navigation'
import { observe, onDispose, state, view } from '../../lib/viewModel'
import { manager } from '../accounts/session'
import { ProjectDirectory } from './ProjectDirectory'
import ProjectForm from './ProjectForm'
import ProjectTransferDialog from './ProjectTransferDialog'
import { type Page, type Project } from './api'
type DirectoryPage = Page<Project> & { image_count?: number; category_count?: number }
type Props = {} & {}
export default view<Props>(() => {
  const router = navigationService()
  const importing = state(false)
  const search = state(''),
    archived = state(false),
    page = state(1),
    pageSize = state(12)
  const summary = state<Pick<DirectoryPage, 'image_count' | 'category_count'>>({})
  const loadedScope = state<{ search: string; archived: boolean }>()
  const projects = state<Project[]>([]),
    total = state(0),
    loading = state(false),
    error = state(''),
    creating = state(false)
  let controller: AbortController | undefined
  async function load() {
    controller?.abort()
    const current = new AbortController()
    controller = current
    loading.value = true
    error.value = ''
    try {
      const query = new URLSearchParams({
        search: search.value.trim(),
        archived: String(archived.value),
        page: String(page.value),
        page_size: String(pageSize.value),
      })
      const result = await request<DirectoryPage>(`/projects?${query}`, { signal: current.signal })
      if (current.signal.aborted) return
      const lastPage = Math.max(1, Math.ceil(result.total / pageSize.value))
      if (page.value > lastPage) {
        page.value = lastPage
        return
      }
      loadedScope.value = { search: search.value, archived: archived.value }
      summary.value = { image_count: result.image_count, category_count: result.category_count }
      projects.value = result.items
      total.value = result.total
    } catch (cause) {
      if (!current.signal.aborted) {
        total.value = 0
        projects.value = []
        error.value = message(cause)
      }
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }
  function filter(value: string) {
    search.value = value
    if (page.value !== 1) page.value = 1
    else void load()
  }
  function setArchived(value: boolean) {
    page.value = 1
    archived.value = value
  }
  function saved(project: Project) {
    creating.value = false
    void router.push(`/projects/${project.id}/images`)
  }
  observe([page, pageSize, archived], () => void load(), { immediate: true })
  onDispose(() => controller?.abort())
  const host = () =>
    createElement(ProjectDirectory, {
      projects: projects.value,
      total: total.value,
      images: summary.value.image_count,
      categories: summary.value.category_count,
      page: page.value,
      pageSize: pageSize.value,
      loadingStats:
        loading.value &&
        (loadedScope.value?.search !== search.value ||
          loadedScope.value?.archived !== archived.value),
      onPageChange: (nextPage, nextSize) => {
        page.value = nextSize === pageSize.value ? nextPage : 1
        pageSize.value = nextSize
      },
      loading: loading.value,
      error: error.value,
      manager: manager.value,
      archived: archived.value,
      search: search.value,
      onSearch: filter,
      onArchiveFilter: setArchived,
      onCreate: () => {
        creating.value = true
      },
      onImport: () => {
        importing.value = true
      },
      onRetry: load,
    })
  const bindings = { creating, importing }
  return () => {
    const creating = bindings.creating.value
    const importing = bindings.importing.value

    return (
      <>
        {host()}
        {creating ? (
          <ProjectForm
            onClose={() => {
              bindings.creating.value = false
            }}
            onSaved={saved}
          />
        ) : null}
        {importing ? (
          <ProjectTransferDialog
            onClose={() => {
              bindings.importing.value = false
            }}
            onChanged={load}
          />
        ) : null}
      </>
    )
  }
})
