<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { NAlert, NButton, NTable } from 'naive-ui'
import { request, message } from '../../lib/http'
import { projectPath } from '../projects/api'
import { stateLabels, type Quality } from './api'
const props = defineProps<{ projectId: string }>()
const data = ref<Quality>(),
  error = ref(''),
  busy = ref(false)
async function load() {
  busy.value = true
  error.value = ''
  try {
    data.value = await request<Quality>(`${projectPath(props.projectId)}/quality`)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
onMounted(load)
const categories = computed(() =>
  [...(data.value?.categories ?? [])].sort(
    (a, b) => b.objects - a.objects || a.name.localeCompare(b.name),
  ),
)
const maxObjects = computed(() => categories.value[0]?.objects || 1)
</script>
<template>
  <div class="panel-heading">
    <div>
      <h2>数据质量</h2>
      <p>选择标注状态，进入工作台查看对应图片。</p>
    </div>
    <NButton :loading="busy" @click="load">刷新检查</NButton>
  </div>
  <NAlert v-if="error" type="error" :show-icon="false" role="alert">{{ error }}</NAlert>
  <template v-if="data">
    <div class="quality-stats">
      <RouterLink
        v-for="(label, state) in stateLabels"
        :key="state"
        :to="{ path: `/projects/${projectId}/annotate`, query: { state } }"
        ><span>{{ label }}</span
        ><strong>{{ data.states[state].toLocaleString() }}</strong
        ><small>查看图片</small></RouterLink
      >
    </div>
    <NAlert :type="data.tiny_images ? 'warning' : 'success'" :show-icon="false" class="feedback"
      >{{
        data.tiny_images
          ? `${data.tiny_images} 张图片包含宽或高小于 3 像素的目标框，请确认是否误操作。`
          : '未发现宽或高小于 3 像素的目标框。'
      }}<RouterLink
        v-if="data.tiny_images"
        :to="{ path: `/projects/${projectId}/annotate`, query: { quality: 'tiny' } }"
      >
        查看问题图片</RouterLink
      ></NAlert
    >
    <div v-if="data.categories.length" class="table-wrap">
      <NTable :bordered="false"
        ><thead>
          <tr>
            <th>类别标识</th>
            <th>中文说明</th>
            <th>目标数量</th>
            <th>涉及图片</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="category in categories" :key="category.id">
            <td>
              <span class="color-dot" :style="{ background: category.color }" />{{ category.name }}
            </td>
            <td>{{ category.description || '—' }}</td>
            <td>
              <div class="class-frequency">
                <strong>{{ category.objects }}</strong
                ><span aria-hidden="true"
                  ><i
                    :style="{
                      width: `${(100 * category.objects) / maxObjects}%`,
                      background: category.color,
                    }"
                /></span>
              </div>
            </td>
            <td>{{ category.images }}</td>
          </tr>
        </tbody></NTable
      >
    </div>
    <p v-else class="muted">暂无类别统计。</p>
    <p v-if="data.categories.length" class="muted">按已保存标注统计，同一张图片可计入多个类别。</p>
  </template>
</template>
<style scoped>
.class-frequency {
  display: flex;
  align-items: center;
  gap: 12px;
  font-variant-numeric: tabular-nums;
}
.class-frequency strong {
  min-width: 3ch;
}
.class-frequency span {
  width: min(10vw, 150px);
  height: 5px;
  background: var(--surface-soft);
  border-radius: 3px;
  overflow: hidden;
}
.class-frequency i {
  display: block;
  height: 100%;
}
</style>
