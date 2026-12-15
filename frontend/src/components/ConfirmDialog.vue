<script setup>
import { useUiStore } from '../stores/ui';
import ModalShell from './ModalShell.vue';

const ui = useUiStore();
</script>

<template>
  <ModalShell
    :model-value="!!ui.confirmState"
    :title="ui.confirmState?.title || '确认操作'"
    @update:model-value="ui.settle(false)"
  >
    <p class="detail">{{ ui.confirmState?.detail || '' }}</p>
    <template #footer>
      <button class="btn ghost" @click="ui.settle(false)">取消</button>
      <button class="btn danger" @click="ui.settle(true)">{{ ui.confirmState?.action || '确认' }}</button>
    </template>
  </ModalShell>
</template>

<style scoped>
.detail {
  margin: 4px 0 8px;
  color: var(--ink-dim);
  font-size: 13px;
  line-height: 1.7;
}
</style>
