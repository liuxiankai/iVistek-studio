import { createElement } from 'react'
import { useNotices } from '../../components/controls'
import { view } from '../../lib/viewModel'
import { ProjectEditor } from './ProjectEditor'
import type { Project } from './api'

type Props = { project?: Project } & {
  onClose?: (...args: []) => void
  onSaved?: (...args: [project: Project]) => void
}
export default view<Props>((props) => {
  const notices = useNotices()
  const host = () =>
    createElement(ProjectEditor, {
      project: props.project,
      onClose: () => props.onClose?.(),
      onSaved: (project: Project) => {
        notices.success(props.project ? '项目已更新' : '项目已创建')
        props.onSaved?.(project)
      },
    })

  return () => {
    return <>{host()}</>
  }
})
