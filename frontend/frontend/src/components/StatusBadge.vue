<script setup>
import { computed } from 'vue'
import { statusLabel, statusTone } from '../utils/format'
const props = defineProps({ status: { type: String, required: true }, label: { type: String, default: '' } })
const tone = computed(() => statusTone(props.status))
</script>
<template><span :class="['status-badge', `status-${tone}`]"><i></i>{{ label || statusLabel[status] || status }}</span></template>
