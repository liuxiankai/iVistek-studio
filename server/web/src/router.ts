import { createRouter, createWebHistory } from 'vue-router'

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
      path: '/projects/:projectId/:tab(images|categories|imports|quality|datasets|training|validation|settings)?',
      component: () => import('./features/projects/ProjectDetail.vue'),
      meta: { title: '项目详情' },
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
      path: '/system',
      component: () => import('./features/system/SystemOverview.vue'),
      meta: { title: '运行状态' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/projects' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
router.afterEach((route) => {
  document.title = `${String(route.meta.title ?? '工作台')} · iVistek Studio`
})
