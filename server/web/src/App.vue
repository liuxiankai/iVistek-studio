<script setup lang="ts">
import {
  ScanLine,
  Activity,
  FolderKanban,
  ChevronRight,
  FolderOpen,
  Monitor,
  History,
  Settings2,
} from '@lucide/vue'
import { computed, h } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  NConfigProvider,
  NMessageProvider,
  NMenu,
  darkTheme,
  zhCN,
  dateZhCN,
  type MenuOption,
} from 'naive-ui'
import { useAppearance } from './features/appearance/useAppearance'
import AppearanceMenu from './features/appearance/AppearanceMenu.vue'
import { recentProjects } from './features/projects/navigation'
import { projectPageTitle, projectSection } from './features/projects/sections'
import brandLogo from './assets/brand/ivistek-logo.svg'
import brandLogoDark from './assets/brand/ivistek-logo-dark.svg'
import brandIcon from './assets/brand/ivistek-icon.svg'
import AssistantWidget from './features/assistant/AssistantWidget.vue'
import { assistantWindow } from './features/assistant/state'

const appearance = useAppearance()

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
]
const detectionMenu: MenuOption[] = [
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
  {
    key: 'stations',
    label: () => h(RouterLink, { to: '/stations' }, { default: () => '工位管理' }),
    icon: () => h(Monitor, { size: 18 }),
  },
]
const systemMenu: MenuOption[] = [
  {
    key: 'system',
    label: () => h(RouterLink, { to: '/system' }, { default: () => '运行状态' }),
    icon: () => h(Activity, { size: 18 }),
  },
  {
    key: 'system/settings',
    label: () => h(RouterLink, { to: '/system/settings' }, { default: () => '系统设置' }),
    icon: () => h(Settings2, { size: 18 }),
  },
]
const menuGroups = [
  { label: '模型开发', aria: '主导航', options: projectMenu },
  { label: '现场检测', aria: '现场检测导航', options: detectionMenu },
  { label: '系统管理', aria: '系统导航', options: systemMenu },
]
const navigationKey = computed(() => (route.params.projectId ? 'projects' : route.path.slice(1)))
const currentProject = computed(() =>
  recentProjects.value.find((p) => p.id === route.params.projectId),
)
const currentTab = computed(() =>
  route.path.endsWith('/annotate') ? 'annotate' : String(route.params.tab || 'images'),
)
const currentTitle = computed(() =>
  route.params.projectId
    ? projectPageTitle(currentTab.value)
    : String(route.meta.title ?? '工作台'),
)
const currentSection = computed(() => projectSection(currentTab.value))
const area = computed(() =>
  route.path.startsWith('/system')
    ? '系统管理'
    : route.path.startsWith('/projects') || route.path === '/assistant'
      ? '模型开发'
      : '现场检测',
)
</script>

<template>
  <NConfigProvider
    :theme="appearance.scheme.value === 'dark' ? darkTheme : null"
    :theme-overrides="appearance.theme.value.overrides"
    :locale="zhCN"
    :date-locale="dateZhCN"
  >
    <NMessageProvider placement="top-right" :max="1" :duration="2400">
      <div
        class="layout"
        :class="{ 'is-annotating': $route.path.endsWith('/annotate') }"
        :inert="assistantWindow.open && assistantWindow.expanded && $route.path !== '/assistant'"
      >
        <aside class="sidebar">
          <RouterLink class="brand" to="/projects" aria-label="iVistek Studio 首页">
            <img
              class="brand-logo"
              :src="appearance.scheme.value === 'dark' ? brandLogoDark : brandLogo"
              alt=""
              width="480"
              height="128"
            />
            <img class="brand-icon" :src="brandIcon" alt="" width="128" height="128" />
          </RouterLink>
          <template v-for="group in menuGroups" :key="group.label">
            <p class="navigation-label">{{ group.label }}</p>
            <nav :aria-label="group.aria">
              <NMenu
                :collapsed="$route.path.endsWith('/annotate')"
                :collapsed-width="64"
                :collapsed-icon-size="20"
                :options="group.options"
                :value="navigationKey"
                :indent="12"
                @update:value="selectNavigation"
              />
            </nav>
          </template>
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
          <div class="sidebar-footer">
            <img :src="brandIcon" alt="" width="28" height="28" />
            <div><strong>iVistek Studio</strong><span>机器视觉工作台</span></div>
            <span class="edition-label">开发版</span>
          </div>
        </aside>
        <div class="workspace">
          <header class="workspace-bar">
            <nav class="breadcrumb" aria-label="当前位置">
              <template v-if="$route.params.projectId">
                <RouterLink to="/projects">全部项目</RouterLink><ChevronRight :size="14" />
                <RouterLink :to="`/projects/${$route.params.projectId}/images`">{{
                  currentProject?.name || '项目'
                }}</RouterLink>
                <template v-if="currentSection?.pages.length">
                  <ChevronRight :size="14" /><RouterLink
                    :to="`/projects/${$route.params.projectId}/${currentSection.tab}`"
                    >{{ currentSection.name }}</RouterLink
                  >
                </template>
              </template>
              <span v-else>{{ area }}</span>
              <ChevronRight :size="14" /><span class="breadcrumb-current" aria-current="page">{{
                currentTitle
              }}</span>
            </nav>
            <div class="workspace-tools">
              <span class="workspace-caption">iVistek <span>/</span> 机器视觉开发平台</span>
              <AppearanceMenu :value="appearance.preference.value" @change="appearance.update" />
            </div>
          </header>
          <main :class="{ 'is-annotation': $route.path.endsWith('/annotate') }">
            <RouterView v-slot="{ Component }"
              ><component :is="Component" :key="$route.params.projectId"
            /></RouterView>
          </main>
        </div>
      </div>
      <AssistantWidget />
    </NMessageProvider>
  </NConfigProvider>
</template>
