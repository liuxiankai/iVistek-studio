import { App } from 'antd'
import { useEffect } from 'react'
type AlertColor = 'success' | 'info' | 'warning' | 'error'
interface Notice {
  text: string
  severity: AlertColor
}
const notices = new EventTarget()
const send = (severity: AlertColor) => (text: string) =>
  notices.dispatchEvent(new CustomEvent<Notice>('notice', { detail: { text, severity } }))
const actions = {
  success: send('success'),
  warning: send('warning'),
  info: send('info'),
  error: send('error'),
}
export const useNotices = () => actions

export function Notices() {
  const { message } = App.useApp()
  useEffect(() => {
    function show(event: Event) {
      const { severity, text } = (event as CustomEvent<Notice>).detail
      void message.open({
        type: severity,
        content: <span role={severity === 'error' ? 'alert' : 'status'}>{text}</span>,
        duration: severity === 'error' ? 6 : 3.2,
      })
    }
    notices.addEventListener('notice', show)
    return () => notices.removeEventListener('notice', show)
  }, [message])
  return null
}
