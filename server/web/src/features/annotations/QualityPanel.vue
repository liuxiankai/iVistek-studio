<script setup lang="ts">
import { onMounted, ref } from 'vue'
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
</script>
<template>
  <div class="panel-heading">
    <div>
      <h2>标注质量</h2>
      <p>统计已保存的标注，点击状态进入工作台处理。越界框和无效类别在保存时拦截。</p>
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
    <div class="table-wrap">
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
          <tr v-for="category in data.categories" :key="category.id">
            <td>
              <span class="color-dot" :style="{ background: category.color }" />{{ category.name }}
            </td>
            <td>{{ category.description || '—' }}</td>
            <td>{{ category.objects }}</td>
            <td>{{ category.images }}</td>
          </tr>
        </tbody></NTable
      >
    </div>
    <p class="muted">
      类别统计基于已保存的标注。同一张图片可能包含多个类别。“已标注”不代表已通过人工复核，请在训练前检查误标和漏标。
    </p>
  </template>
</template>
