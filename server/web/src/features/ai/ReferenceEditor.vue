<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { NAlert, NButton, NFormItem, NInput, NSelect } from 'naive-ui'
import AppDialog from '../../components/AppDialog.vue'
import AnnotationCanvas from '../annotations/AnnotationCanvas.vue'
import type { Box } from '../annotations/api'
import { projectPath, categoryLabel, type Category } from '../projects/api'
import { message, request } from '../../lib/http'
import type { ReferenceProfile } from './api'
const props = defineProps<{ projectId: string; category: Category }>()
const emit = defineEmits<{ close: [] }>()
const path = `${projectPath(props.projectId)}/categories/${props.category.id}/ai`
const profile = ref<ReferenceProfile>(),
  error = ref(''),
  busy = ref(false),
  feedback = ref('')
const upload = ref<HTMLInputElement>(),
  src = ref(''),
  width = ref(0),
  height = ref(0),
  boxes = ref<Box[]>([]),
  selected = ref('')
const kind = ref<'example' | 'counterexample'>('example'),
  note = ref('')
async function load() {
  try {
    profile.value = await request<ReferenceProfile>(path)
    error.value = ''
  } catch (e) {
    error.value = message(e)
  }
}
async function action(operation: () => Promise<ReferenceProfile>) {
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    profile.value = await operation()
    feedback.value = '参考资料已保存'
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function choose(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  error.value = ''
  src.value = ''
  boxes.value = []
  if (file.size > 5_000_000) {
    error.value = '参考图片不能超过 5 MB'
    return
  }
  try {
    const value = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = reject
      reader.readAsDataURL(file)
    })
    const image = new Image()
    image.src = value
    await image.decode()
    if (image.naturalWidth * image.naturalHeight > 40_000_000) throw new Error('图片像素过多')
    width.value = image.naturalWidth
    height.value = image.naturalHeight
    src.value = value
  } catch {
    error.value = '参考图片无法读取，请选择 JPEG 或 PNG 图片'
  }
  if (upload.value) upload.value.value = ''
}
function regionChanged(value: Box[]) {
  boxes.value = value.slice(-1)
}
async function add() {
  if (!profile.value || !boxes.value[0]) return
  const { x, y, width, height } = boxes.value[0]
  const before = profile.value.revision
  await action(() =>
    request<ReferenceProfile>(`${path}/references`, {
      method: 'POST',
      body: JSON.stringify({
        revision: before,
        kind: kind.value,
        note: note.value,
        image_base64: src.value.split(',')[1],
        region: { x, y, width, height },
      }),
    }),
  )
  if (profile.value.revision > before) {
    src.value = ''
    boxes.value = []
    note.value = ''
  }
}
function wholeImage() {
  boxes.value = [
    {
      id: crypto.randomUUID(),
      category_id: props.category.id,
      kind: 'bbox',
      x: 0,
      y: 0,
      width: 1,
      height: 1,
    },
  ]
}
onMounted(load)
</script>
<template>
  <AppDialog
    :title="`类别参考资料 · ${categoryLabel(category)}`"
    wide
    :busy="busy"
    @close="emit('close')"
  >
    <div class="dialog-body reference-body">
      <NAlert v-if="error" type="error" :show-icon="false"
        >{{ error }} <NButton text @click="load">重新载入</NButton></NAlert
      >
      <NAlert v-if="feedback" type="success" :show-icon="false">{{ feedback }}</NAlert>
      <template v-if="profile">
        <NFormItem label="识别与标注规则"
          ><NInput
            v-model:value="profile.instructions"
            type="textarea"
            :maxlength="2000"
            :disabled="busy"
            placeholder="描述外观特征、易混淆零件，以及遮挡时的标注规则"
        /></NFormItem>
        <NButton
          :disabled="busy"
          @click="
            action(() =>
              request(path, {
                method: 'PUT',
                body: JSON.stringify({
                  revision: profile!.revision,
                  instructions: profile!.instructions,
                }),
              }),
            )
          "
          >保存说明</NButton
        >
        <div class="reference-grid">
          <article v-for="reference in profile.references" :key="reference.id">
            <img :src="`/api${path}/references/${reference.id}`" alt="类别参考图片" /><strong>{{
              reference.kind === 'example' ? '正向样例' : '易混淆反例'
            }}</strong>
            <p>{{ reference.note || '未填写说明' }}</p>
            <NButton
              size="small"
              type="error"
              :disabled="busy"
              @click="
                action(() =>
                  request(`${path}/references/${reference.id}?revision=${profile!.revision}`, {
                    method: 'DELETE',
                  }),
                )
              "
              >删除样例</NButton
            >
          </article>
        </div>
        <p class="section-note">
          每类最多 8
          张。至少一张正向样例才能生成候选标注。优先使用实际装配照片；上传后请框出参考零件。
        </p>
        <input
          ref="upload"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          hidden
          @change="choose"
        />
        <NButton :disabled="busy || profile.references.length >= 8" @click="upload?.click()"
          >添加参考图片</NButton
        >
        <template v-if="src">
          <div class="reference-canvas">
            <AnnotationCanvas
              :src="src"
              :width="width"
              :height="height"
              :boxes="boxes"
              :categories="[category]"
              :category="category.id"
              :selected="selected"
              :readonly="busy"
              @change="regionChanged"
              @select="selected = $event"
            />
          </div>
          <NButton :disabled="busy" @click="wholeImage">整张图片就是参考零件</NButton>
          <NFormItem label="样例类型"
            ><NSelect
              v-model:value="kind"
              :disabled="busy"
              :options="[
                { label: '正向样例', value: 'example' },
                { label: '易混淆反例（不能识别成该类）', value: 'counterexample' },
              ]"
          /></NFormItem>
          <NInput
            v-model:value="note"
            :disabled="busy"
            :maxlength="500"
            placeholder="说明此图片的特征或容易混淆的原因"
          />
          <NButton type="primary" :disabled="busy || !boxes.length" @click="add"
            >保存框选样例</NButton
          >
        </template>
      </template>
    </div>
    <footer class="dialog-footer">
      <NButton :disabled="busy" @click="emit('close')">关闭</NButton>
    </footer>
  </AppDialog>
</template>
<style scoped>
.reference-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-height: 72vh;
  overflow: auto;
}
.reference-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.reference-grid article {
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.reference-grid img {
  width: 100%;
  height: 110px;
  object-fit: contain;
  display: block;
  margin-bottom: 8px;
}
.reference-grid p {
  font-size: 12px;
  overflow-wrap: anywhere;
}
.reference-canvas {
  height: 360px;
  display: flex;
  flex-shrink: 0;
  overflow: hidden;
}
</style>
