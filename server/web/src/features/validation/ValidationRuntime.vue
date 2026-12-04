<script setup lang="ts">
import type { ValidationRun } from './api'
defineProps<{ run: ValidationRun }>()
const labels: Record<string, string> = {
  ultralytics: 'Ultralytics',
  torch: 'PyTorch',
  cuda: 'CUDA 构建',
  device: '实际设备',
  device_name: '设备名称',
  precision: '计算精度',
  preprocessing: '图像预处理',
  postprocessing: '预测后处理',
}
</script>
<template>
  <details class="validation-runtime">
    <summary>
      验证口径与实际运行环境 ·
      {{ Object.keys(run.context.runtime ?? {}).length ? '已记录' : '未记录' }}
    </summary>
    <p v-if="!Object.keys(run.context.runtime ?? {}).length" class="muted">
      {{
        run.completed
          ? '此报告缺少实际推理环境。重新验证可记录当前口径，旧结果保持不变。'
          : '第一张图片完成后记录实际推理环境。'
      }}
    </p>
    <dl>
      <dt>评估算法</dt>
      <dd>{{ run.context.evaluator ?? '未记录' }}</dd>
      <dt>数据指纹</dt>
      <dd>{{ run.context.dataset_fingerprint ?? '未记录' }}</dd>
      <dt>模型指纹</dt>
      <dd>{{ run.context.model_sha256 ?? '未记录' }}</dd>
      <template v-for="(value, key) in run.context.runtime" :key="key"
        ><dt>{{ labels[key] ?? key }}</dt>
        <dd>{{ value }}</dd></template
      >
    </dl>
    <p class="muted">
      指标为当前置信度和匹配 IoU 下的结果。环境记录用于核对执行条件，不等同于现场速度验收。
    </p>
  </details>
</template>
<style scoped>
.validation-runtime {
  margin: 16px 0;
  font-size: 12px;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
dl {
  display: grid;
  grid-template-columns: 130px 1fr;
  gap: 8px 18px;
}
dt {
  color: var(--muted);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
