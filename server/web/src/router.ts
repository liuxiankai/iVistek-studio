import { createRouter, createWebHistory } from 'vue-router'
import { projectPageTitle } from './features/projects/sections'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/projects' },
    {
      path: '/projects',
      component: () => import('./features/projects/ProjectList.vue'),
      meta: { title: '项目管理' },
    },
    {
      path: '/projects/:projectId/:tab(images|categories|imports|quality|datasets|training|validation|settings|ai-tasks)?',
      component: () => import('./features/projects/ProjectDetail.vue'),
      meta: { title: '项目详情' },
    },
    {
      path: '/assistant',
      component: () => import('./features/assistant/AssistantPage.vue'),
      meta: { title: 'AI 助手' },
    },
    {
      path: '/projects/:projectId/assistant',
      redirect: (route) => ({
        path: '/assistant',
        query: { ...route.query, project: String(route.params.projectId) },
      }),
    },
    {
      path: '/projects/:projectId/annotate',
      component: () => import('./features/annotations/AnnotationWorkbench.vue'),
      meta: { title: '标注工作台' },
    },
    {
      path: '/detection',
      component: () => import('./features/detection/DetectionWorkspace.vue'),
      meta: { title: '检测应用' },
    },
    {
      path: '/detection-records',
      component: () => import('./features/detection/records/RecordsPage.vue'),
      meta: { title: '检测记录' },
    },
    {
      path: '/stations',
      component: () => import('./features/stations/StationList.vue'),
      meta: { title: '工位管理' },
    },
    {
      path: '/system/settings',
      component: () => import('./features/system/SystemSettings.vue'),
      meta: { title: '系统设置' },
    },
    {
      path: '/system',
      component: () => import('./features/system/SystemOverview.vue'),
      meta: { title: '运行状态' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/projects' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
router.afterEach((route) => {
  const title =
    route.params.projectId && !route.path.endsWith('/annotate')
      ? projectPageTitle(String(route.params.tab || 'images'))
      : String(route.meta.title ?? '工作台')
  document.title = `${title} · iVistek Studio`
})
