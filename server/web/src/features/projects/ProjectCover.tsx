import { Flex } from 'antd'
import { FolderOpen } from 'lucide-react'
import { derive, state, view } from '../../lib/viewModel'
import { imageUrl, type Project } from './api'
type Props = { project: Project }
export default view<Props>((props) => {
  const src = derive(() =>
    props.project.cover_image_id
      ? imageUrl(props.project.id, props.project.cover_image_id, 'thumbnail')
      : '',
  )
  const failed = state('')
  const bindings = { src, failed }
  return () => {
    const src = bindings.src.value
    const failed = bindings.failed.value

    return (
      <Flex
        align="center"
        justify="center"
        aria-hidden="true"
        style={{
          // Card 的 cover 槽位会把直接子元素强制设为 display:block，需显式声明才能居中
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          aspectRatio: '2.3',
          overflow: 'hidden',
          background:
            'linear-gradient(135deg, var(--ant-color-fill-quaternary) 0%, var(--ant-color-fill-secondary) 100%)',
        }}
      >
        {src && failed !== src ? (
          <img
            key={src}
            src={src}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
            alt=""
            loading="lazy"
            onError={() => {
              bindings.failed.value = src
            }}
          />
        ) : (
          <FolderOpen size={36} color="var(--ant-color-text-quaternary)" />
        )}
      </Flex>
    )
  }
})
