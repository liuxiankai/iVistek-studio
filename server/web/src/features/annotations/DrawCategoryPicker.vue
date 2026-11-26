<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { Check, Search, X } from '@lucide/vue'
import { categoryLabel, type Category } from '../projects/api'

const props = defineProps<{
  x: number
  y: number
  categories: Pick<Category, 'id' | 'name' | 'description' | 'color'>[]
  selected: string
}>()
const emit = defineEmits<{ choose: [id: string]; close: [] }>()
const panel = ref<HTMLElement>()
const search = ref('')
const highlighted = ref(props.selected)
let observer: ResizeObserver | undefined
const position = ref({ left: props.x + 12, top: props.y + 12 })
const items = computed(() =>
  props.categories.filter((item) =>
    categoryLabel(item).toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)
function place() {
  const rect = panel.value?.getBoundingClientRect()
  if (!rect) return
  position.value = {
    left: Math.max(8, Math.min(props.x + 12, innerWidth - rect.width - 8)),
    top: Math.max(
      8,
      props.y + 12 + rect.height <= innerHeight - 8 ? props.y + 12 : props.y - rect.height - 12,
    ),
  }
}
function outside(event: PointerEvent) {
  if (!panel.value?.contains(event.target as Node)) emit('close')
}
function key(event: KeyboardEvent) {
  if (event.isComposing || event.type !== 'keydown') return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopImmediatePropagation()
    emit('close')
    return
  }
  if ((event.target as HTMLElement)?.closest('input,textarea,[contenteditable="true"]')) return
  if (event.ctrlKey || event.metaKey || event.altKey) {
    emit('close')
    return
  }
  const digit = /^[1-9]$/.test(event.key) ? props.categories[Number(event.key) - 1] : undefined
  if (digit) {
    event.preventDefault()
    event.stopImmediatePropagation()
    emit('choose', digit.id)
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    event.stopImmediatePropagation()
    const index = items.value.findIndex((item) => item.id === highlighted.value)
    highlighted.value =
      items.value[
        (index + (event.key === 'ArrowDown' ? 1 : -1) + items.value.length) % items.value.length
      ]?.id ?? ''
    void nextTick(() => {
      const button = panel.value?.querySelector<HTMLElement>('[data-highlighted="true"]')
      button?.focus({ preventScroll: true })
      button?.scrollIntoView({ block: 'nearest' })
    })
  } else if (
    event.key === 'Enter' &&
    event.target === document.activeElement &&
    !(event.target as HTMLElement)?.closest('button')
  ) {
    event.preventDefault()
    event.stopImmediatePropagation()
    emit('choose', items.value.find((item) => item.id === highlighted.value)?.id ?? props.selected)
  } else if (['a', 'd', 'b', 'v', 'h', 'Delete', 'Backspace', ' '].includes(event.key))
    emit('close')
}
onMounted(() => {
  place()
  observer = new ResizeObserver(place)
  if (panel.value) observer.observe(panel.value)
  document.addEventListener('pointerdown', outside, true)
  window.addEventListener('keydown', key, true)
  window.addEventListener('resize', place)
})
onUnmounted(() => {
  observer?.disconnect()
  document.removeEventListener('pointerdown', outside, true)
  window.removeEventListener('keydown', key, true)
  window.removeEventListener('resize', place)
})
</script>
<template>
  <Teleport to="body">
    <section
      ref="panel"
      class="draw-category-picker"
      role="dialog"
      aria-label="新标注类别"
      :style="{ left: `${position.left}px`, top: `${position.top}px` }"
      @wheel.stop
    >
      <header>
        <strong>选择类别</strong
        ><button
          type="button"
          aria-label="关闭类别列表"
          title="保留当前类别（Esc）"
          @click="emit('close')"
        >
          <X :size="15" />
        </button>
      </header>
      <label v-if="categories.length > 8" class="draw-category-search"
        ><Search :size="14" /><input
          v-model="search"
          aria-label="搜索新标注类别"
          placeholder="搜索类别"
      /></label>
      <div class="draw-category-options">
        <button
          v-for="item in items"
          :key="item.id"
          type="button"
          :aria-label="`新标注选择 ${categoryLabel(item)}`"
          :aria-pressed="item.id === selected"
          :data-highlighted="item.id === highlighted"
          @mouseenter="highlighted = item.id"
          @click="emit('choose', item.id)"
        >
          <span class="color-dot" :style="{ background: item.color }" /><span
            class="draw-category-name"
            ><strong>{{ item.name }}</strong
            ><small v-if="item.description">{{ item.description }}</small></span
          ><Check v-if="item.id === selected" :size="14" /><kbd
            v-if="categories.indexOf(item) < 9"
            >{{ categories.indexOf(item) + 1 }}</kbd
          >
        </button>
        <p v-if="!items.length">没有匹配的类别</p>
      </div>
      <footer>1–9 选择 · Esc 保留当前类别</footer>
    </section>
  </Teleport>
</template>
<style scoped>
.draw-category-picker {
  position: fixed;
  z-index: 1000;
  width: 248px;
  max-height: calc(100vh - 16px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 9px;
  box-shadow: var(--shadow-raised);
  color: var(--text);
  font-size: 12px;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
}
header button {
  border: 0;
  background: transparent;
  cursor: pointer;
  color: var(--muted);
  display: flex;
  padding: 4px;
}
.draw-category-search {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 8px;
  padding: 6px;
  border: 1px solid var(--border);
  border-radius: 5px;
}
input {
  background: transparent;
  color: var(--text);
  border: 0;
  outline: none;
  min-width: 0;
  width: 100%;
  font: inherit;
}
.draw-category-options {
  overflow-y: auto;
  min-height: 0;
  max-height: 250px;
  padding: 5px;
}
.draw-category-options button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
  font: inherit;
}
.draw-category-options button[data-highlighted='true'],
.draw-category-options button:hover {
  background: var(--accent-soft);
}
.draw-category-options button[aria-pressed='true'] {
  color: var(--accent);
}
.draw-category-name {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}
.draw-category-name strong,
.draw-category-name small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.draw-category-name strong {
  font-weight: 500;
}
.draw-category-name small {
  color: var(--muted);
}
kbd {
  color: var(--subtle);
  border: 1px solid var(--border);
  padding: 0 4px;
  border-radius: 3px;
  font-size: 10px;
}
footer {
  padding: 8px 12px;
  font-size: 11px;
  color: var(--subtle);
  border-top: 1px solid var(--border);
}
</style>
