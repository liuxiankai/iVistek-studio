<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { NButton } from 'naive-ui'
import { MessageSquare, Maximize2, Minimize2, X } from '@lucide/vue'
import { assistantWindow, openAssistant } from './state'
import { getProject } from '../projects/api'

const AssistantPanel = defineAsyncComponent(() => import('./AssistantPanel.vue'))
const route = useRoute()
const projectName = ref('')
const dialog = ref<HTMLElement>()
const launcher = ref<HTMLButtonElement>()
const isStandalone = computed(() => route.path === '/assistant')
watch(
  () => assistantWindow.projectId,
  async (id) => {
    projectName.value = ''
    if (!id) return
    try {
      const project = await getProject(id)
      if (assistantWindow.projectId === id) projectName.value = project.name
    } catch {
      if (assistantWindow.projectId === id) projectName.value = '项目不可用，请清除上下文'
    }
  },
)
function open() {
  // Retain an explicitly selected context when reopening, even after page navigation.
  if (!assistantWindow.mounted && typeof route.params.projectId === 'string')
    openAssistant(route.params.projectId)
  else openAssistant()
}
function close() {
  assistantWindow.open = false
  void nextTick(() => launcher.value?.focus())
}
function clearContext() {
  assistantWindow.projectId = ''
  assistantWindow.images = []
}
function keyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') close()
  if (event.key !== 'Tab' || !assistantWindow.expanded) return
  const items = Array.from(
    dialog.value?.querySelectorAll<HTMLElement>(
      'button:not([disabled]),a[href],input:not([disabled]),textarea:not([disabled]),[tabindex="0"]',
    ) || [],
  ).filter((el) => el.getClientRects().length)
  const first = items[0],
    last = items.at(-1)
  if (
    event.shiftKey &&
    (document.activeElement === first || document.activeElement === dialog.value)
  ) {
    event.preventDefault()
    last?.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first?.focus()
  }
}
function followLink(event: MouseEvent) {
  const link = event.target instanceof Element ? event.target.closest('a[href]') : null
  const href = link?.getAttribute('href')
  if (href?.startsWith('/') && !href.startsWith('//') && !event.ctrlKey && !event.metaKey) close()
}
watch(
  () => assistantWindow.open,
  async (open) => {
    if (open) {
      await nextTick()
      dialog.value?.focus()
    }
  },
)
</script>
<template>
  <Transition name="assistant-launch">
    <button
      v-if="!assistantWindow.open && !isStandalone"
      ref="launcher"
      type="button"
      class="assistant-launcher"
      :class="{ 'annotation-launcher': route.path.endsWith('/annotate') }"
      aria-label="打开 AI 助手"
      @click="open"
    >
      <MessageSquare :size="21" /><span>AI 助手</span>
    </button>
  </Transition>
  <Teleport to="body">
    <Transition name="assistant-window">
      <div
        v-if="assistantWindow.mounted"
        v-show="assistantWindow.open && !isStandalone"
        ref="dialog"
        class="assistant-window"
        :class="{ expanded: assistantWindow.expanded }"
        role="dialog"
        :aria-modal="assistantWindow.expanded"
        aria-label="AI 助手对话窗口"
        tabindex="-1"
        @keydown.stop="keyDown"
        @click="followLink"
      >
        <AssistantPanel
          :full="assistantWindow.expanded"
          :visible="assistantWindow.open && !isStandalone"
          :context-project-id="assistantWindow.projectId"
          :context-project-name="projectName"
          :images="assistantWindow.images"
          :initial-thread="assistantWindow.thread"
          @thread="assistantWindow.thread = $event"
          @clear-context="clearContext"
        >
          <template #window-controls>
            <NButton
              text
              :aria-label="assistantWindow.expanded ? '缩小对话窗口' : '全屏对话'"
              :title="assistantWindow.expanded ? '缩小' : '全屏'"
              @click="assistantWindow.expanded = !assistantWindow.expanded"
              ><component :is="assistantWindow.expanded ? Minimize2 : Maximize2" :size="17"
            /></NButton>
            <NButton text aria-label="收起 AI 助手" title="收起，后台任务继续" @click="close"
              ><X :size="18"
            /></NButton>
          </template>
        </AssistantPanel>
      </div>
    </Transition>
  </Teleport>
</template>
<style scoped>
.assistant-launcher {
  position: fixed;
  right: 26px;
  bottom: 24px;
  z-index: 900;
  border: 1px solid var(--border);
  border-radius: 28px;
  background: var(--surface);
  color: var(--accent);
  box-shadow: 0 5px 24px rgb(0 0 0 / 12%);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 13px 19px;
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color 160ms ease,
    border-color 160ms ease;
}
.assistant-launcher:hover {
  background: var(--accent-soft);
  border-color: var(--accent);
}
.assistant-launcher.annotation-launcher {
  position: static;
  height: 32px;
  padding: 0 12px;
  gap: 6px;
  font-size: 12px;
  box-shadow: none;
}
.annotation-launcher svg {
  width: 15px;
  height: 15px;
}
.assistant-window {
  position: fixed;
  left: calc(100vw - 544px);
  top: calc(100dvh - min(760px, calc(100dvh - 100px)) - 24px);
  width: 520px;
  height: min(760px, calc(100dvh - 100px));
  z-index: 1000;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: var(--surface);
  box-shadow: 0 12px 55px rgb(0 0 0 / 17%);
  overflow: hidden;
  outline: none;
  transform-origin: bottom right;
  transition:
    left 260ms cubic-bezier(0.22, 1, 0.36, 1),
    top 260ms cubic-bezier(0.22, 1, 0.36, 1),
    width 260ms cubic-bezier(0.22, 1, 0.36, 1),
    height 260ms cubic-bezier(0.22, 1, 0.36, 1),
    box-shadow 260ms ease;
}
.assistant-window.expanded {
  left: 16px;
  top: 16px;
  width: calc(100vw - 32px);
  height: calc(100dvh - 32px);
}
.assistant-window-enter-active {
  transition:
    opacity 190ms ease,
    transform 220ms cubic-bezier(0.22, 1, 0.36, 1);
}
.assistant-window-leave-active {
  transition:
    opacity 150ms ease,
    transform 170ms ease;
  pointer-events: none;
}
.assistant-window-enter-from,
.assistant-window-leave-to {
  opacity: 0;
  transform: translateY(12px) scale(0.96);
}
.assistant-launch-enter-active,
.assistant-launch-leave-active {
  transition:
    opacity 140ms ease,
    transform 160ms ease;
}
.assistant-launch-enter-from,
.assistant-launch-leave-to {
  opacity: 0;
  transform: translateY(6px) scale(0.94);
}
@media (prefers-reduced-motion: reduce) {
  .assistant-window,
  .assistant-window-enter-active,
  .assistant-window-leave-active,
  .assistant-launcher,
  .assistant-launch-enter-active,
  .assistant-launch-leave-active {
    transition: none;
  }
  .assistant-window-enter-from,
  .assistant-window-leave-to,
  .assistant-launch-enter-from,
  .assistant-launch-leave-to {
    transform: none;
  }
}
.assistant-window :deep(.assistant-panel) {
  height: 100%;
  min-height: 0;
  border: 0;
  border-radius: 0;
}
</style>
