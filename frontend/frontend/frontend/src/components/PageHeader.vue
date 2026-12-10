<script setup>
defineProps({ eyebrow: String, title: String, description: String })
</script>
<template>
  <div class="page-header">
    <div><span v-if="eyebrow" class="eyebrow">{{ eyebrow }}</span><h2>{{ title }}</h2><p v-if="description">{{ description }}</p></div>
    <div class="page-actions"><slot /></div>
  </div>
</template>
