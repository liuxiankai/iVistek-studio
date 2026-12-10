import { activeRoute, navigationService } from '../../lib/navigation'
import { derive, view } from '../../lib/viewModel'
import type { Project } from '../projects/api'
import AIJobsDialog from './AIJobsDialog'
type Props = { project: Project } & { onSaved?: (...args: []) => void }
export default view<Props>((props) => {
  const route = activeRoute(),
    router = navigationService()
  const jobId = derive(() => (typeof route.query.job === 'string' ? route.query.job : ''))
  function selectJob(job: string) {
    if (job === jobId.value) return
    void router.replace({ query: { ...route.query, job: job || undefined } })
  }
  const bindings = { jobId }
  return () => {
    const jobId = bindings.jobId.value
    const { project } = props
    return (
      <>
        <section aria-label="项目 AI 任务">
          <AIJobsDialog
            projectId={project.id}
            imageIds={[]}
            readonly={project.archived}
            embedded
            initialJob={jobId}
            onSelectedJob={selectJob}
            onSaved={() => {
              props.onSaved?.()
            }}
          />
        </section>
      </>
    )
  }
})
