import type { MenuDataItem } from '@ant-design/pro-components'
import { FolderOpen, ClipboardList, Monitor, HardDrive, Activity, Settings } from 'lucide-react'
export function studioMenu(inspection: boolean, admin: boolean): MenuDataItem[] {
  const menu: MenuDataItem[] = [
    { name: '项目管理', path: '/projects', icon: <FolderOpen size={18} /> },
  ]
  if (inspection)
    menu.push({
      name: '现场检测',
      key: 'inspection',
      icon: <Monitor size={18} />,
      children: [
        { name: '检测模板', path: '/inspection/templates', icon: <ClipboardList size={16} /> },
        { name: '设备管理', path: '/inspection/devices', icon: <Monitor size={16} /> },
      ],
    })
  if (admin)
    menu.push({
      name: '系统管理',
      key: 'system-admin',
      icon: <Settings size={18} />,
      children: [
        { name: '存储管理', path: '/system/storage', icon: <HardDrive size={16} /> },
        { name: '运行状态', path: '/system', icon: <Activity size={16} /> },
        { name: '系统设置', path: '/system/settings', icon: <Settings size={16} /> },
      ],
    })
  return menu
}
