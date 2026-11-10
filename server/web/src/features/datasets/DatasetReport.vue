<script setup lang="ts">
import { NAlert, NTable } from 'naive-ui'
import { splitLabels, type DatasetReport } from './api'
defineProps<{ report: DatasetReport; iteration?: boolean }>()
</script>
<template>
  <div class="dataset-counts">
    <div v-for="(label, split) in splitLabels" :key="split">
      <span>{{ label }}</span
      ><strong>{{ report.splits[split].toLocaleString() }}</strong
      ><small>张图片</small>
    </div>
    <div>
      <span>标注目标</span><strong>{{ report.objects.toLocaleString() }}</strong
      ><small>无目标图片 {{ report.empty_images }} 张</small>
    </div>
  </div>
  <p v-if="iteration" class="muted">
    相对基础版本：保留 {{ report.changes.retained }} 张，新增 {{ report.changes.added }} 张，{{
      report.changes.changed
    }}
    张标注或图片信息有变化。新增 {{ report.changes.categories_added }} 个类别，{{
      report.changes.categories_changed
    }}
    个类别信息有修改。
  </p>
  <NAlert v-if="report.errors.length" type="error" :show-icon="false" class="feedback" role="alert"
    ><strong>需处理后才能创建</strong>
    <ul>
      <li v-for="item in report.errors" :key="item">{{ item }}</li>
    </ul></NAlert
  >
  <NAlert v-if="report.warnings.length" type="warning" :show-icon="false" class="feedback"
    ><strong>检查提示</strong>
    <ul class="dataset-notices">
      <li v-for="(item, index) in report.warnings" :key="index">{{ item }}</li>
    </ul></NAlert
  >
  <div class="table-wrap dataset-category-table">
    <NTable :bordered="false" size="small"
      ><thead>
        <tr>
          <th>训练序号</th>
          <th>类别标识</th>
          <th>中文说明</th>
          <th>训练目标</th>
          <th>验证目标</th>
          <th>测试目标</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in report.categories" :key="item.id">
          <td>{{ item.class_index }}</td>
          <td>{{ item.name }}</td>
          <td>{{ item.description || '—' }}</td>
          <td>{{ item.train }}</td>
          <td>{{ item.val }}</td>
          <td>{{ item.test }}</td>
        </tr>
      </tbody></NTable
    >
  </div>
</template>
