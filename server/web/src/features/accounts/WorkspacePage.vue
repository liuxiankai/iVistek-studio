<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NInput, NSelect, NAlert, NTable } from 'naive-ui'
import { request, message } from '../../lib/http'
import { space, session, roles, manager, type ProjectRole, type SpaceRole } from './session'

const props = defineProps<{ project?: string }>()
interface Member {
  id: string
  email: string
  role: SpaceRole
  project_role: ProjectRole | null
}
interface Invitation {
  email: string
  project_id: string | null
  expires: number
}
interface Usage {
  projects: { image_bytes: number; model_bytes: number; trainings: number }[]
  events: { email: string; operation: string; resource: string; created_at: string }[]
}
const base = computed(() => '/account/spaces/' + (space.value?.id ?? ''))
const email = ref(''),
  role = ref<ProjectRole>('annotator'),
  spaceName = ref(''),
  newSpace = ref(false)
const members = ref<Member[]>([]),
  invites = ref<Invitation[]>([]),
  usage = ref<Usage | null>(null)
const link = ref(''),
  error = ref(''),
  busy = ref(false)
const options = (items: (ProjectRole | SpaceRole)[]) =>
  items.map((value) => ({ value, label: roles[value] }))
let sequence = 0
async function load() {
  const n = ++sequence
  error.value = ''
  link.value = ''
  if (!space.value || (!props.project && !manager.value)) return
  try {
    const data = await request<{ items: Member[]; invites: Invitation[] }>(
      base.value + '/members' + (props.project ? '?project=' + props.project : ''),
    )
    if (n !== sequence) return
    members.value = data.items
    invites.value = data.invites
    if (!props.project) usage.value = await request<Usage>(base.value + '/usage')
  } catch (e) {
    if (n === sequence) error.value = message(e)
  }
}
watch([() => props.project, base], load, { immediate: true })
async function act(path: string, method: string, body?: object) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const res = await request<{ token?: string }>(path, {
      method,
      body: body ? JSON.stringify(body) : undefined,
    })
    if (path === '/account/spaces') {
      location.replace('/workspace')
      return
    }
    await load()
    if (res.token) {
      link.value = location.origin + '/workspace#invite=' + res.token
      email.value = ''
    }
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
function changeRole(m: Member, value: string) {
  if (
    value === 'owner' &&
    !window.confirm(
      '将工作空间所有权转交给 ' +
        m.email +
        (space.value?.id === 'default'
          ? '？平台管理权限也将转交，你的角色将变为管理员。'
          : '？你的角色将变为管理员。'),
    )
  )
    return
  void act(base.value + '/members/' + m.id, 'PUT', { role: value }).then(() => {
    if (!error.value && value === 'owner') location.reload()
  })
}
function remove(m: Member) {
  if (window.confirm('从工作空间移除 ' + m.email + '？'))
    void act(base.value + '/members/' + m.id, 'DELETE')
}
const totalBytes = computed(
  () => usage.value?.projects.reduce((s, p) => s + p.image_bytes + p.model_bytes, 0) ?? 0,
)
async function copy() {
  try {
    await navigator.clipboard.writeText(link.value)
  } catch {
    error.value = '请选中并复制邀请链接。'
  }
}
</script>
<template>
  <section class="team-page">
    <header class="panel-heading">
      <div>
        <h2>{{ project ? '项目成员' : space?.name || '工作空间' }}</h2>
        <p v-if="!project">
          {{ session.user }} · {{ space ? roles[space.role] : '暂无可访问的空间' }}
        </p>
      </div>
      <NButton v-if="!project && space?.role === 'owner'" @click="newSpace = !newSpace"
        >创建工作空间</NButton
      >
    </header>
    <form
      v-if="newSpace"
      class="team-line"
      @submit.prevent="act('/account/spaces', 'POST', { name: spaceName })"
    >
      <NInput
        v-model:value="spaceName"
        placeholder="新工作空间名称"
        aria-label="新工作空间名称"
        maxlength="80"
      /><NButton attr-type="submit" :disabled="busy || !spaceName.trim()">创建并切换</NButton>
    </form>
    <NAlert v-if="error" type="error" role="alert">{{ error }}</NAlert>
    <template v-if="project || manager">
      <form
        class="team-line"
        @submit.prevent="
          act(base + '/invites', 'POST', {
            email,
            project_id: project ?? null,
            project_role: role,
          })
        "
      >
        <NInput
          v-model:value="email"
          placeholder="受邀邮箱"
          aria-label="受邀邮箱"
          :input-props="{ type: 'email', required: true }"
        />
        <NSelect
          v-if="project"
          v-model:value="role"
          aria-label="邀请角色"
          :options="options(['lead', 'engineer', 'annotator', 'viewer'])"
        />
        <NButton type="primary" attr-type="submit" :disabled="busy || !email.trim()"
          >生成邀请链接</NButton
        >
      </form>
      <div v-if="link" class="team-link">
        <label
          >将链接单独发给受邀人，有效期 7 天。<NInput
            :value="link"
            readonly
            aria-label="邀请链接" /></label
        ><NButton @click="copy">复制链接</NButton>
      </div>
      <NTable size="small"
        ><thead>
          <tr>
            <th>成员</th>
            <th>{{ project ? '项目角色' : '空间角色' }}</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in members" :key="m.id">
            <td>{{ m.email }}</td>
            <td>
              <NSelect
                v-if="project && m.role === 'member'"
                :value="m.project_role"
                :options="options(['lead', 'engineer', 'annotator', 'viewer'])"
                clearable
                placeholder="未分配"
                aria-label="项目角色"
                :disabled="busy"
                @update:value="
                  (v) => act(base + '/projects/' + project + '/members/' + m.id, 'PUT', { role: v })
                "
              />
              <NSelect
                v-else-if="!project && space?.role === 'owner' && m.id !== session.user_id"
                :value="m.role"
                :options="options(['admin', 'member', 'owner'])"
                :disabled="busy"
                aria-label="空间角色"
                @update:value="(v) => changeRole(m, v)"
              />
              <span v-else>{{ roles[m.role] }}</span>
            </td>
            <td>
              <NButton
                v-if="
                  !project && m.role !== 'owner' && (space?.role === 'owner' || m.role === 'member')
                "
                text
                :disabled="busy"
                @click="remove(m)"
                >移除</NButton
              >
            </td>
          </tr>
        </tbody></NTable
      >
      <section v-if="invites.length">
        <h3>待接受邀请</h3>
        <div v-for="i in invites" :key="i.email + (i.project_id ?? '')" class="team-invite">
          <span>{{ i.email }}</span
          ><NButton
            text
            :disabled="busy"
            @click="
              act(
                base +
                  '/invites?email=' +
                  encodeURIComponent(i.email) +
                  (i.project_id ? '&project=' + i.project_id : ''),
                'DELETE',
              )
            "
            >撤销邀请</NButton
          >
        </div>
      </section>
      <div v-if="!project && usage">
        <h3>空间用量</h3>
        <p>
          {{ usage.projects.length }} 个项目 · 原图和模型 {{ (totalBytes / 1048576).toFixed(1) }} MB
          · 训练任务 {{ usage.projects.reduce((s, p) => s + p.trainings, 0) }} 次
        </p>
        <details v-if="usage.events.length">
          <summary>最近操作记录</summary>
          <p v-for="(e, index) in usage.events" :key="index">
            {{ e.created_at }} UTC · {{ e.email }} · {{ e.operation }} · {{ e.resource }}
          </p>
        </details>
      </div>
    </template>
  </section>
</template>
<style scoped>
.team-page {
  max-width: 960px;
  display: grid;
  gap: 18px;
}
.team-page h2,
.team-page h3 {
  margin: 0 0 6px;
}
.team-line,
.team-link,
.team-invite {
  display: flex;
  align-items: center;
  gap: 12px;
}
.team-line .n-input {
  max-width: 340px;
}
.team-line .n-select {
  width: 160px;
}
.team-link label {
  flex: 1;
}
.team-invite {
  justify-content: space-between;
  padding: 5px 0;
}
.team-page td .n-select {
  max-width: 180px;
}
</style>
