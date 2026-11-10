<script setup lang="ts">
import { NButton, NAlert, NTag } from 'naive-ui'
import { RefreshCw, Server, Monitor } from '@lucide/vue'
import { useSystem } from './useSystem'
import PluginStatus from './PluginStatus.vue'

const { services, expected, online, busy, error, updated, refresh } = useSystem()
const labels = {
  platform: '平台管理',
  trainer: '模型训练',
  inference: '模型推理',
  station: '工位连接',
}
const states = {
  online: '已连接',
  offline: '未连接',
  unauthorized: '认证失败',
  incompatible: '版本不匹配',
}
const descriptions = {
  platform: '数据、工位配置与检测场景的统一管理入口',
  trainer: '执行训练任务，产生可追溯的模型版本',
  inference: '为服务端检测流程提供模型识别能力',
  station: '执行视频采集、现场通信与画面推送',
}
</script>

<template>
  <header class="page-header">
    <div>
      <h1>运行状态</h1>
      <p>服务端统一管理，工位端连接现场。</p>
    </div>
    <NButton :disabled="busy" :loading="busy" @click="refresh">
      <RefreshCw :size="16" />{{ busy ? '正在检查' : '刷新状态' }}
    </NButton>
  </header>
  <div class="section-heading system-heading">
    <h2>
      {{ expected.length ? '服务连接状态' : '等待服务响应' }}
    </h2>
    <span v-if="expected.length">{{ online }} / {{ expected.length }} 已连接</span>
  </div>
  <NAlert v-if="error" class="feedback" type="error" :show-icon="false" role="alert">{{
    error
  }}</NAlert>
  <div v-if="expected.length" class="service-list">
    <article v-for="role in expected" :key="role" :aria-label="labels[role]">
      <span class="service-icon"
        ><component :is="role === 'station' ? Monitor : Server" :size="21"
      /></span>
      <div class="service-description">
        <h3>{{ labels[role] }}</h3>
        <p>{{ descriptions[role] }}</p>
      </div>
      <NTag
        size="small"
        :bordered="false"
        :type="
          services.find((item) => item.role === role)?.state === 'online'
            ? 'success'
            : services.find((item) => item.role === role)?.state === 'offline'
              ? 'default'
              : 'warning'
        "
        >{{
          services.find((item) => item.role === role)
            ? states[services.find((item) => item.role === role)!.state]
            : '状态未知'
        }}</NTag
      >
    </article>
  </div>
  <p v-else-if="!error" class="empty">正在读取服务状态…</p>
  <p class="caption">
    连接状态仅表示进程可访问，不表示训练或检测功能已实现。<span v-if="updated && !error"
      >更新于 {{ updated.toLocaleTimeString('zh-CN', { hour12: false }) }}</span
    >
  </p>
  <PluginStatus />
  <section class="ownership" aria-label="系统分工">
    <div>
      <span class="section-number">01 / 服务端</span>
      <h3>数据与检测的中心</h3>
      <p>网页、平台、训练、推理、工位注册与配置，以及不同场景的检测插件。</p>
    </div>
    <div>
      <span class="section-number">02 / 工位端</span>
      <h3>连接每一个现场</h3>
      <p>视频采集、上位机与数字孪生通信、检测画面推送。场景判断由服务端完成。</p>
    </div>
  </section>
</template>
