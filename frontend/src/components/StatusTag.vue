<script setup>
import { computed } from 'vue'
import { dictOf } from '../utils/format'

/**
 * 统一的状态标签：页面只写 <StatusTag type="recall" :value="row.status" />，
 * 文案与颜色都来自字典，新增状态时只改字典一处。
 */
const props = defineProps({
  type: { type: String, required: true },
  value: { type: [String, Number], default: '' },
})

const info = computed(() => dictOf(props.type, props.value))
</script>

<template>
  <el-tag :type="info.tag" size="small" disable-transitions>{{ info.label }}</el-tag>
</template>
