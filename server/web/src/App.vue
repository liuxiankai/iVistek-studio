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
import brandLogo from './assets/brand/ivistek-logo.svg'
import brandLogoDark from './assets/brand/ivistek-logo-dark.svg'
import brandIcon from './assets/brand/ivistek-icon.svg'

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
  <NConfigProvider
    :theme="appearance.scheme.value === 'dark' ? darkTheme : null"
    :theme-overrides="appearance.theme.value.overrides"
    :locale="zhCN"
    :date-locale="dateZhCN"
  >
    <NMessageProvider placement="top-right" :max="1" :duration="2400">
      <div class="layout" :class="{ 'is-annotating': $route.path.endsWith('/annotate') }">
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
            <img :src="brandIcon" alt="" width="28" height="28" />
            <div><strong>iVistek Studio</strong><span>机器视觉工作台</span></div>
            <span class="edition-label">开发版</span>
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
    </NMessageProvider>
  </NConfigProvider>
</template>
