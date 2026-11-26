<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { NButton, NTag } from 'naive-ui'
import JudgmentSummary from '../detection/JudgmentSummary.vue'
import { stateLabels } from '../detection/api'
import type { LiveDiagnostic } from './diagnostics'

const props = defineProps<{ live?: LiveDiagnostic; available: boolean }>()
const paused = ref(false),
  log = ref<HTMLElement>(),
  now = ref(Date.now())
const clock = setInterval(() => {
  now.value = Date.now()
}, 500)
onUnmounted(() => clearInterval(clock))
const reply = computed(() => props.live?.reply)
const connected = computed(
  () => props.available && props.live?.fresh && props.live.state === 'connected',
)
const valid = computed(
  () =>
    connected.value &&
    reply.value?.valid &&
    (reply.value.terminal || now.value / 1000 - (props.live?.last_received_at ?? 0) <= 5),
)
const lastSequence = computed(() => props.live?.events?.at(-1)?.sequence ?? 0)
watch(lastSequence, async () => {
  if (!paused.value) {
    await nextTick()
    if (log.value) log.value.scrollTop = log.value.scrollHeight
  }
})
watch(paused, async (value) => {
  if (!value) {
    await nextTick()
    if (log.value) log.value.scrollTop = log.value.scrollHeight
  }
})
function time(value?: number) {
  return value ? new Date(value * 1000).toLocaleTimeString() : '尚未收到'
}
const kinds: Record<string, string> = {
  start: '启动检测',
  status: '查询结果',
  subscribe: '订阅结果',
  stop: '停止检测',
  ready: '认证成功',
  snapshot: '检测快照',
  error: '错误',
  disconnected: '连接关闭',
}
</script>

<template>
  <section class="live-feedback" aria-label="联调连接实际反馈">
    <div class="feedback-title">
      <h3>本连接收到的结果</h3>
      <NTag :type="connected ? 'success' : 'default'" :bordered="false" size="small">
        {{
          connected
            ? live?.request_id && !reply?.terminal
              ? '已订阅，持续接收'
              : '连接已建立'
            : '未实时连接'
        }}
      </NTag>
    </div>
    <p class="feedback-note">仅显示模拟连接实际收到的消息；通过工位心跳上报，页面通常延迟数秒。</p>
    <div class="feedback-stats">
      <span
        >已发送 <strong>{{ live?.sent ?? 0 }}</strong></span
      >
      <span
        >已接收 <strong>{{ live?.received ?? 0 }}</strong></span
      >
      <span
        >最近结果 <strong>{{ time(live?.last_received_at) }}</strong></span
      >
    </div>
    <p v-if="live?.request_id" class="request-identity">订阅请求 {{ live.request_id }}</p>
    <div v-if="reply?.type === 'snapshot'" class="received-result">
      <p>
        产品 {{ reply.product_id || '—' }} · 方案 {{ reply.plan_name || '—' }} ·
        {{ stateLabels[reply.state ?? ''] ?? reply.state }}
      </p>
      <template v-if="valid">
        <JudgmentSummary :value="reply.judgment" />
        <div class="received-counts">
          <span v-for="category in reply.categories ?? []" :key="category.id">
            {{ category.description || category.name }}
            <strong>{{ reply.result?.scene.counts[category.id] ?? 0 }}</strong>
          </span>
        </div>
      </template>
      <p v-else class="feedback-note">
        {{
          connected
            ? '当前暂无新鲜有效结果；下方原始消息保留接收时的内容。'
            : '连接已中断或状态过期，已清空实时结果显示。'
        }}
      </p>
      <p v-if="reply.message">{{ reply.message }}</p>
      <p v-if="reply.image_receipt?.received">
        已接收并解码画面：帧 {{ reply.image_receipt.sequence }}，{{ reply.image_receipt.bytes }}
        字节。
      </p>
      <details>
        <summary>最后一次结果原文（接收时快照）</summary>
        <pre>{{ JSON.stringify(reply, null, 2) }}</pre>
      </details>
    </div>
    <p v-else class="feedback-empty">
      连接后发送启动或订阅指令，后续收到的检测结果会持续显示在这里。
    </p>
    <div class="feedback-title">
      <h3>连续收发记录</h3>
      <NButton size="small" @click="paused = !paused">{{
        paused ? '恢复自动滚动' : '暂停自动滚动'
      }}</NButton>
    </div>
    <p class="feedback-note">最近 40 条 · 不保存凭据和图像内容 · 暂停滚动不会停止接收</p>
    <div ref="log" class="message-log" aria-label="连续收发记录">
      <p v-if="!live?.events?.length" class="feedback-empty">尚无通信记录。</p>
      <details
        v-for="event in live?.events ?? []"
        :key="`${live?.connection_id}:${event.sequence}`"
      >
        <summary>
          <time>{{ time(event.at) }}</time>
          <span :class="event.direction">{{
            event.direction === 'sent' ? '发送' : event.direction === 'received' ? '接收' : '连接'
          }}</span>
          <strong>{{ kinds[event.kind] ?? event.kind }}</strong>
          <small v-if="event.request_id">{{ event.request_id.slice(0, 8) }}</small>
        </summary>
        <pre
          >{{ event.payload
          }}{{ event.truncated ? '\n…记录过长已截断，完整末次结果可在上方展开。' : '' }}</pre>
      </details>
    </div>
  </section>
</template>

<style scoped>
.live-feedback {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 18px;
  background: var(--surface);
  display: grid;
  gap: 12px;
  align-content: start;
  min-width: 0;
}
.feedback-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
h3 {
  margin: 0;
  font-size: 14px;
}
p {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
}
.feedback-note,
.feedback-empty,
.request-identity {
  color: var(--muted);
}
.request-identity {
  overflow-wrap: anywhere;
}
.feedback-stats,
.received-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
}
.feedback-stats {
  padding: 12px;
  background: var(--surface-soft);
  border-radius: 8px;
}
.received-result {
  display: grid;
  gap: 10px;
}
.received-counts span {
  padding: 5px 9px;
  background: var(--accent-soft);
  border-radius: 5px;
}
.feedback-empty {
  padding: 20px 0;
}
.message-log {
  height: 300px;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px;
}
.message-log details {
  border-bottom: 1px solid var(--border);
  padding: 9px 6px;
}
summary {
  cursor: pointer;
  font-size: 12px;
}
.message-log summary {
  display: flex;
  gap: 10px;
  align-items: center;
}
time,
small {
  color: var(--muted);
}
.sent {
  color: var(--accent);
}
.received {
  color: var(--text-secondary);
}
pre {
  max-height: 240px;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 11px;
}
</style>
