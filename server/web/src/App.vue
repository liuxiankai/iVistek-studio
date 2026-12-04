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
  HardDrive,
  Users,
} from '@lucide/vue'
import { computed, defineAsyncComponent, h, onMounted, onUnmounted, ref } from 'vue'
import {
  platformAdmin,
  session,
  space,
  refreshSession,
  switchSpace,
} from './features/accounts/session'
import { request, message } from './lib/http'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { NConfigProvider, NMessageProvider, NMenu, darkTheme, zhCN, dateZhCN } from 'naive-ui'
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
const LoginPage = defineAsyncComponent(() => import('./features/accounts/LoginPage.vue'))
const invitation = new URLSearchParams(location.hash.slice(1)).get('invite') ?? ''
const loaded = ref(false),
  accountError = ref('')
function expired() {
  location.reload()
}
onMounted(async () => {
  window.addEventListener('ivistek-session-expired', expired)
  await refreshSession()
  loaded.value = true
})
onUnmounted(() => window.removeEventListener('ivistek-session-expired', expired))
async function changeWorkspace(e: Event) {
  try {
    await switchSpace((e.target as HTMLSelectElement).value)
  } catch (err) {
    accountError.value = message(err)
  }
}
async function logout() {
  try {
    await request('/account/logout', { method: 'POST' })
    location.replace('/projects')
  } catch (err) {
    accountError.value = message(err)
  }
}

const route = useRoute(),
  router = useRouter()
function selectNavigation(key: string) {
  // In the collapsed rail the icon itself must navigate, not just the label link.
  if (route.path.endsWith('/annotate')) void router.push(`/${key}`)
}

function destination(key: string, name: string, glyph: typeof ScanLine) {
  return {
    key,
    name,
    glyph,
    label: () => h(RouterLink, { to: `/${key}` }, { default: () => name }),
    icon: () => h(glyph, { size: 18 }),
  }
}
const menuGroups = computed(() =>
  [
    {
      label: '模型开发',
      aria: '主导航',
      options: [destination('projects', '项目管理', FolderKanban)],
    },
    {
      label: '现场检测',
      aria: '现场检测导航',
      options: [
        destination('detection', '检测应用', ScanLine),
        destination('detection-records', '检测记录', History),
        destination('stations', '工位管理', Monitor),
      ],
    },
    {
      label: '系统管理',
      aria: '系统导航',
      options: [
        destination('system/storage', '存储管理', HardDrive),
        destination('system', '运行状态', Activity),
        destination('system/settings', '系统设置', Settings2),
      ],
    },
  ].filter((group) => platformAdmin.value || group.label === '模型开发'),
)
const projectArea = computed(() => route.path === '/projects' || Boolean(route.params.projectId))
const inProject = computed(
  () => Boolean(route.params.projectId) && !route.path.endsWith('/annotate'),
)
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
  route.path.startsWith('/system') || route.path === '/workspace'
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
      <p v-if="!loaded" role="status">正在读取登录状态…</p>
      <LoginPage v-else-if="!session.user || invitation" :invitation="invitation" />
      <div
        v-else
        class="layout"
        :class="{
          'is-annotating': $route.path.endsWith('/annotate'),
          'project-area': projectArea,
          'in-project': inProject,
        }"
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
          <label v-if="session.spaces?.length" class="space-picker"
            ><span>工作空间</span
            ><select :value="space?.id || ''" aria-label="切换工作空间" @change="changeWorkspace">
              <option v-if="!space" value="" disabled>选择空间</option>
              <option v-for="s in session.spaces" :key="s.id" :value="s.id">{{ s.name }}</option>
            </select></label
          >
          <template v-for="group in menuGroups" :key="group.label">
            <p class="navigation-label">{{ group.label }}</p>
            <nav :aria-label="group.aria">
              <template v-if="projectArea && !$route.path.endsWith('/annotate')">
                <RouterLink
                  v-for="item in group.options"
                  :key="item.key"
                  class="studio-nav-link"
                  :to="`/${item.key}`"
                  :class="{ active: navigationKey === item.key }"
                  :title="item.name"
                  :aria-label="item.name"
                >
                  <component :is="item.glyph" :size="17" /><span>{{ item.name }}</span>
                </RouterLink>
              </template>
              <NMenu
                v-else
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
            <RouterLink to="/workspace" class="workspace-entry" aria-label="工作空间设置"
              ><Users :size="16" />工作空间</RouterLink
            >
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
              <span v-if="accountError" role="alert">{{ accountError }}</span>
              <button class="logout-button" type="button" @click="logout">退出登录</button>
              <span v-if="!projectArea" class="workspace-caption"
                >iVistek <span>/</span> 机器视觉开发平台</span
              >
              <AssistantWidget v-if="platformAdmin" />
              <AppearanceMenu :value="appearance.preference.value" @change="appearance.update" />
            </div>
          </header>
          <RouterView v-slot="{ Component, route: page }">
            <main
              :key="JSON.stringify([page.matched[0]?.path, page.params.projectId])"
              class="page-enter"
              :class="{ 'is-annotation': page.path.endsWith('/annotate') }"
            >
              <component
                :is="Component"
                v-if="
                  platformAdmin ||
                  page.path === '/workspace' ||
                  (space && page.path.startsWith('/projects'))
                "
              />
              <RouterLink v-else to="/workspace">进入工作空间</RouterLink>
            </main>
          </RouterView>
        </div>
      </div>
    </NMessageProvider>
  </NConfigProvider>
</template>
<style scoped>
.space-picker {
  display: grid;
  gap: 4px;
  padding: 8px 15px;
  color: inherit;
  font-size: 12px;
}
.space-picker select {
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 7px;
  color: var(--text);
  background: var(--surface);
}
.workspace-entry {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: inherit;
}
.is-annotating .space-picker {
  display: none;
}
.logout-button {
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  cursor: pointer;
}
.logout-button:hover {
  color: var(--text);
}
.sidebar-footer:has(.workspace-entry) > img,
.sidebar-footer:has(.workspace-entry) > div,
.sidebar-footer:has(.workspace-entry) > .edition-label {
  display: none;
}
</style>
