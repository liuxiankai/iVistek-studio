import { App, ConfigProvider, theme } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { useEffect, useSyncExternalStore, type ReactNode } from 'react'
import type { ProSettings } from '@ant-design/pro-components'
import { Notices } from './Notices'
const media = window.matchMedia('(prefers-reduced-motion: reduce)')
function subscribe(change: () => void) {
  media.addEventListener('change', change)
  return () => media.removeEventListener('change', change)
}
export function StudioTheme({
  settings,
  children,
}: {
  settings: Partial<ProSettings>
  children: ReactNode
}) {
  const reduced = useSyncExternalStore(subscribe, () => media.matches)
  const dark = settings.navTheme === 'realDark'
  useEffect(() => {
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
  }, [dark])
  return (
    <ConfigProvider
      locale={zhCN}
      button={{ autoInsertSpace: false }}
      theme={{
        algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: { colorPrimary: settings.colorPrimary, motion: !reduced },
      }}
    >
      <App>
        {children}
        <Notices />
      </App>
    </ConfigProvider>
  )
}
