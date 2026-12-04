<script setup lang="ts">
import { computed, ref } from 'vue'
import { NAlert, NButton, NInput } from 'naive-ui'
import { HttpError, message, request } from '../../lib/http'
import { session, sessionError, refreshSession } from './session'
import brand from '../../assets/brand/ivistek-logo.svg'
const props = defineProps<{ invitation: string }>()
const setup = computed(() => !!session.value.setup_required)
const confirmed = ref('')
const email = ref(''),
  password = ref(''),
  busy = ref(false),
  error = ref('')
async function submit() {
  if (busy.value) return
  if (setup.value && password.value !== confirmed.value) {
    error.value = '两次输入的密码不同。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    await request('/account/' + (setup.value ? 'setup' : props.invitation ? 'accept' : 'login'), {
      method: 'POST',
      body: JSON.stringify({
        email: email.value.trim(),
        password: password.value,
        ...(props.invitation && !setup.value ? { token: props.invitation } : {}),
      }),
    })
    password.value = ''
    location.replace(
      setup.value
        ? '/workspace'
        : props.invitation
          ? '/projects'
          : location.pathname + location.search,
    )
  } catch (e) {
    error.value = message(e)
    if (setup.value && e instanceof HttpError && e.status === 409) await refreshSession()
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <main class="account-login">
    <form @submit.prevent="submit">
      <img :src="brand" alt="iVistek Studio" />
      <h1>{{ setup ? '创建首个所有者账号' : invitation ? '接受团队邀请' : '登录工作空间' }}</h1>
      <p v-if="setup" class="muted">
        {{
          session.can_setup
            ? '此账号将管理平台和默认工作空间。已有项目会出现在该空间中。'
            : '请先在服务端本机使用所有者初始化命令创建账号，然后刷新本页登录。'
        }}
      </p>
      <p v-else-if="invitation" class="muted">
        使用受邀邮箱。首次加入请设置密码，已有账号请输入原密码。
      </p>
      <template v-if="!setup || session.can_setup">
        <label class="field"
          >邮箱<NInput
            v-model:value="email"
            :input-props="{
              'aria-label': '邮箱',
              type: 'email',
              autocomplete: 'username',
              required: true,
            }"
        /></label>
        <label class="field"
          >密码<NInput
            v-model:value="password"
            type="password"
            :input-props="{
              'aria-label': '密码',
              autocomplete: setup ? 'new-password' : invitation ? 'off' : 'current-password',
              required: true,
              minlength: 10,
            }"
        /></label>
        <label v-if="setup" class="field"
          >确认密码<NInput
            v-model:value="confirmed"
            type="password"
            :input-props="{
              'aria-label': '确认密码',
              autocomplete: 'new-password',
              minlength: 10,
              required: true,
            }"
        /></label>
        <small v-if="setup" class="muted">密码至少 10 个字符。</small>
      </template>
      <NAlert v-if="error || sessionError" type="error" role="alert"
        >{{ error || sessionError }}
        <NButton v-if="sessionError" text @click="refreshSession">重新连接</NButton></NAlert
      >
      <NButton
        v-if="!setup || session.can_setup"
        type="primary"
        attr-type="submit"
        :disabled="!!sessionError"
        :loading="busy"
        >{{ setup ? '创建账号并进入工作空间' : invitation ? '接受邀请并进入' : '登录' }}</NButton
      >
    </form>
  </main>
</template>
<style scoped>
.account-login {
  min-height: 100vh;
  display: grid;
  place-content: center;
  background: var(--surface-soft);
}
form {
  width: 370px;
  padding: 32px;
  display: grid;
  gap: 16px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
}
img {
  width: 138px;
  height: auto;
}
h1 {
  font-size: 24px;
  margin: 6px 0;
}
p {
  margin: 0;
}
</style>
