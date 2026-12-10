import { Modal } from 'antd'
import { type HTMLAttributes } from 'react'
type Props = Pick<
  HTMLAttributes<HTMLDivElement>,
  'className' | 'children' | 'onKeyDown' | 'tabIndex' | 'style'
> & {
  title: string
  width?: number | string
  wide?: boolean
  busy?: boolean
  dismissOnBackdrop?: boolean
  onClose?: () => void
}
export default function AppDialog({
  title,
  wide,
  width,
  busy,
  onClose,
  dismissOnBackdrop = false,
  children,
  className,
  ...rest
}: Props) {
  const close = () => {
    if (!busy) onClose?.()
  }
  return (
    <Modal
      open
      centered
      width={width ?? (wide ? 'min(1280px, 94vw)' : 560)}
      title={title}
      footer={null}
      closable={{ disabled: busy, 'aria-label': '关闭弹窗' }}
      keyboard={!busy}
      mask={{ closable: dismissOnBackdrop && !busy }}
      onCancel={close}
      className={className}
      styles={{ body: { maxHeight: '78dvh', overflow: 'auto' } }}
    >
      <div {...rest}>
        <div>{children}</div>
      </div>
    </Modal>
  )
}
