import { Flex, Typography } from 'antd'
import { activeRoute, navigationService } from '../../lib/navigation'
import { derive, observe, state, view } from '../../lib/viewModel'
import { getProject } from '../projects/api'
import AssistantPanel from './AssistantPanel'

type Props = {} & {}
export default view<Props>(() => {
  const route = activeRoute(),
    router = navigationService()
  const projectId = derive(() =>
    typeof route.query.project === 'string' ? route.query.project : '',
  )
  const images = derive(() =>
    projectId.value && typeof route.query.images === 'string'
      ? route.query.images.split(',').filter(Boolean).slice(0, 50)
      : [],
  )
  const projectName = state('')
  observe(
    projectId,
    async (id) => {
      projectName.value = ''
      if (!id) return
      try {
        const project = await getProject(id)
        if (projectId.value === id) projectName.value = project.name
      } catch {
        if (projectId.value === id) projectName.value = '项目不可用，请清除上下文后重新选择'
      }
    },
    { immediate: true },
  )
  function selected(id: string) {
    if (route.query.conversation !== id)
      void router.replace({ query: { ...route.query, conversation: id } })
  }
  function clearContext() {
    void router.replace({ query: { ...route.query, project: undefined, images: undefined } })
  }
  const bindings = { projectId, projectName, images }
  return () => {
    const projectId = bindings.projectId.value
    const projectName = bindings.projectName.value
    const images = bindings.images.value

    return (
      <>
        <Flex align="center" justify="space-between" wrap gap="middle">
          <div>
            <Typography.Title level={2} style={{ marginBlock: 0 }}>
              {'AI 助手'}
            </Typography.Title>
            <p>{'项目洞察与模型开发助手'}</p>
          </div>
        </Flex>
        <div>
          <AssistantPanel
            contextProjectId={projectId}
            contextProjectName={projectName}
            images={images}
            initialThread={
              typeof route.query.conversation === 'string' ? route.query.conversation : ''
            }
            full
            onThread={selected}
            onClearContext={clearContext}
          />
        </div>
      </>
    )
  }
})
