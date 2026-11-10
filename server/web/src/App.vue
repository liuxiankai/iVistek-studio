<script setup lang="ts">
import {
  ScanLine,
  Activity,
  FolderKanban,
  ChevronRight,
  FolderOpen,
  Monitor,
  History,
} from '@lucide/vue'
import { h } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { NConfigProvider, NMessageProvider, NMenu, zhCN, dateZhCN, type MenuOption } from 'naive-ui'
import { themeOverrides } from './theme'
import { recentProjects } from './features/projects/navigation'

const route = useRoute(),
  router = useRouter()
function selectNavigation(key: string) {
  // In the collapsed rail the icon itself must navigate, not just the label link.
  if (route.path.endsWith('/annotate')) void router.push(`/${key}`)
}

const projectMenu: MenuOption[] = [
  {
    key: 'projects',
    label: () => h(RouterLink, { to: '/projects' }, { default: () => '项目管理' }),
    icon: () => h(FolderKanban, { size: 18 }),
  },
  {
    key: 'stations',
    label: () => h(RouterLink, { to: '/stations' }, { default: () => '工位管理' }),
    icon: () => h(Monitor, { size: 18 }),
  },
  {
    key: 'detection',
    label: () => h(RouterLink, { to: '/detection' }, { default: () => '检测应用' }),
    icon: () => h(ScanLine, { size: 18 }),
  },
  {
    key: 'detection-records',
    label: () => h(RouterLink, { to: '/detection-records' }, { default: () => '检测记录' }),
    icon: () => h(History, { size: 18 }),
  },
]
const systemMenu: MenuOption[] = [
  {
    key: 'system',
    label: () => h(RouterLink, { to: '/system' }, { default: () => '运行状态' }),
    icon: () => h(Activity, { size: 18 }),
  },
]
</script>

<template>
  <NConfigProvider :theme-overrides="themeOverrides" :locale="zhCN" :date-locale="dateZhCN">
    <NMessageProvider placement="top-right" :max="1" :duration="2400">
      <div class="layout" :class="{ 'is-annotating': $route.path.endsWith('/annotate') }">
        <aside class="sidebar">
          <RouterLink class="brand" to="/projects" aria-label="iVistek Studio 首页"
            ><span class="brand-mark"><ScanLine :size="22" /></span
            ><span>iVistek <small>Studio</small></span></RouterLink
          >
          <p class="navigation-label">工作空间</p>
          <nav aria-label="主导航">
            <NMenu
              :collapsed="$route.path.endsWith('/annotate')"
              :collapsed-width="64"
              :collapsed-icon-size="20"
              :options="projectMenu"
              :value="
                $route.path.startsWith('/projects')
                  ? 'projects'
                  : $route.path === '/stations'
                    ? 'stations'
                    : $route.path === '/detection'
                      ? 'detection'
                      : $route.path === '/detection-records'
                        ? 'detection-records'
                        : null
              "
              :indent="12"
              @update:value="selectNavigation"
            />
          </nav>
          <template v-if="recentProjects.length">
            <p class="navigation-label">最近访问</p>
            <nav class="recent-projects" aria-label="最近访问的项目">
              <RouterLink
                v-for="project in recentProjects"
                :key="project.id"
                :to="`/projects/${project.id}/images`"
                :class="{ active: $route.params.projectId === project.id }"
                :title="project.name"
              >
                <FolderOpen :size="14" /><span>{{ project.name }}</span
                ><small>{{ project.image_count.toLocaleString() }}</small>
              </RouterLink>
            </nav>
          </template>
          <p class="navigation-label system-label">系统管理</p>
          <nav aria-label="系统导航">
            <NMenu
              :collapsed="$route.path.endsWith('/annotate')"
              :collapsed-width="64"
              :collapsed-icon-size="20"
              :options="systemMenu"
              :value="$route.path === '/system' ? 'system' : null"
              :indent="12"
              @update:value="selectNavigation"
            />
          </nav>
          <div class="sidebar-footer">
            <span class="edition-label">开发版</span><span>iVistek Studio</span>
          </div>
        </aside>
        <div class="workspace">
          <header class="workspace-bar">
            <div class="breadcrumb">
              <RouterLink v-if="$route.params.projectId" to="/projects">全部项目</RouterLink>
              <span v-else>{{ $route.path === '/system' ? '系统管理' : '工作空间' }}</span
              ><ChevronRight :size="14" /><span class="breadcrumb-current">{{
                $route.meta.title
              }}</span>
            </div>
            <span class="workspace-caption">机器视觉开发平台</span>
          </header>
          <main :class="{ 'is-annotation': $route.path.endsWith('/annotate') }">
            <RouterView v-slot="{ Component }"
              ><component :is="Component" :key="$route.params.projectId"
            /></RouterView>
          </main>
        </div>
      </div>
    </NMessageProvider>
  </NConfigProvider>
</template>
