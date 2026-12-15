<script setup>
defineProps({
  title: { type: String, default: '暂无数据' },
  detail: { type: String, default: '' },
});
</script>

<template>
  <div class="empty">
    <strong>{{ title }}</strong>
    <p v-if="detail">{{ detail }}</p>
    <slot />
  </div>
</template>
