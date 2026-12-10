import { Images, Tags, Layers, ChartNoAxesCombined, ScanSearch, Settings2 } from 'lucide-react'

// Existing URLs stay valid; grouping is independent of the page implementation.
export const projectSections = [
  {
    id: 'data',
    name: '数据与标注',
    tab: 'images',
    icon: Images,
    pages: [
      { tab: 'images', name: '图片数据' },
      { tab: 'imports', name: '导入记录' },
      { tab: 'quality', name: '数据质量' },
      { tab: 'recycle-bin', name: '图片回收站' },
    ],
  },
  { id: 'categories', name: '类别与样例', tab: 'categories', icon: Tags, pages: [] },
  { id: 'datasets', name: '数据集版本', tab: 'datasets', icon: Layers, pages: [] },
  {
    id: 'models',
    name: '模型开发',
    tab: 'training',
    icon: ChartNoAxesCombined,
    pages: [
      { tab: 'training', name: '训练与模型' },
      { tab: 'validation', name: '模型验证' },
    ],
  },
  { id: 'ai-tasks', name: 'AI 任务', tab: 'ai-tasks', icon: ScanSearch, pages: [] },
  { id: 'settings', name: '项目设置', tab: 'settings', icon: Settings2, pages: [] },
]

export function projectSection(tab: string) {
  return projectSections.find(
    (section) => section.tab === tab || section.pages.some((page) => page.tab === tab),
  )
}

export function projectPageTitle(tab: string): string {
  if (tab === 'assistant') return 'AI 助手'
  if (tab === 'settings') return '项目设置'
  if (tab === 'annotate') return '标注工作台'
  const section = projectSection(tab)
  return section?.pages.find((page) => page.tab === tab)?.name ?? section?.name ?? '图片数据'
}
