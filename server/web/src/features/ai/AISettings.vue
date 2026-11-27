<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { NAlert, NButton, NCheckbox, NFormItem, NInput, NInputNumber } from 'naive-ui'
import { message, request } from '../../lib/http'
import type { AISettings } from './api'
const endpoint = '/system/ai'
const settings = ref<AISettings>()
const key = ref(''),
  replaceKey = ref(false),
  busy = ref(false),
  error = ref(''),
  feedback = ref('')
async function load() {
  try {
    settings.value = await request<AISettings>(endpoint)
  } catch (e) {
    error.value = message(e)
  }
}
async function save() {
  if (!settings.value) return
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    const config = { ...settings.value, has_key: undefined }
    settings.value = await request<AISettings>(endpoint, {
      method: 'PUT',
      body: JSON.stringify({
        ...config,
        api_key: replaceKey.value || key.value ? key.value : null,
      }),
    })
    key.value = ''
    replaceKey.value = false
    feedback.value = 'AI 配置已保存'
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function test() {
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    feedback.value = (
      await request<{ message: string }>(`${endpoint}/test`, { method: 'POST', timeoutMs: 65000 })
    ).message
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>
<template>
  <section class="ai-settings settings-card">
    <div>
      <h2>多模态 AI 服务</h2>
      <p>
        对话助手和辅助标注共用模型、密钥及每日额度。使用兼容 Chat Completions、支持图片输入和 JSON
        输出的多模态模型；同时兼容流式响应。
      </p>
    </div>
    <NAlert v-if="error" type="error" :show-icon="false"
      >{{ error }} <NButton text @click="load">重新载入</NButton></NAlert
    >
    <NAlert v-if="feedback" type="info" :show-icon="false">{{ feedback }}</NAlert>
    <template v-if="settings">
      <div class="ai-settings-grid">
        <NFormItem label="接口根地址（包含 /v1 等前缀）"
          ><NInput
            v-model:value="settings!.base_url"
            :disabled="busy"
            placeholder="https://服务地址/v1"
        /></NFormItem>
        <NFormItem label="多模态模型名称"
          ><NInput
            v-model:value="settings!.model"
            :disabled="busy"
            placeholder="填写服务商提供的模型 ID"
        /></NFormItem>
        <NFormItem :label="settings!.has_key ? 'API 密钥（已保存，留空保留）' : 'API 密钥'"
          ><NInput
            v-model:value="key"
            type="password"
            autocomplete="new-password"
            :disabled="busy"
            placeholder="密钥仅保存在服务端"
        /></NFormItem>
        <NFormItem label="每日请求上限（UTC 日，含重试）"
          ><NInputNumber
            v-model:value="settings!.daily_requests"
            :min="1"
            :max="1000"
            :disabled="busy"
        /></NFormItem>
        <NFormItem label="每次最大输出 Token"
          ><NInputNumber
            v-model:value="settings!.max_output_tokens"
            :min="512"
            :max="8192"
            :disabled="busy"
        /></NFormItem>
      </div>
      <div class="ai-settings-actions">
        <NCheckbox v-model:checked="settings!.enabled" :disabled="busy">启用 AI 服务</NCheckbox
        ><NCheckbox v-model:checked="replaceKey" :disabled="busy">替换密钥（留空则清除）</NCheckbox
        ><NButton type="primary" :loading="busy" @click="save">保存配置</NButton
        ><NButton :disabled="busy" @click="test">测试已保存连接</NButton>
      </div>
      <p class="section-note">
        标注每批最多 50 张图片，对话每轮最多 6
        次调用，共用每日请求上限。请求次数不等同于金额预算，请在服务商侧设置额度。测试连接仅检查接口和模型列表，不发送项目图片，也不代表视觉识别能力已经验证。
      </p>
    </template>
  </section>
</template>
<style scoped>
.ai-settings {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 16px;
  margin-top: 24px;
}
.ai-settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 24px;
}
.ai-settings-actions {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
}
</style>
