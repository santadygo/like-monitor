<script setup>
import { ref, watch } from 'vue';
import { api } from '../api/client';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import ModalShell from './ModalShell.vue';

const props = defineProps({ modelValue: Object });
const emit = defineEmits(['update:modelValue']);

const data = useDataStore();
const ui = useUiStore();
const form = ref({ group_name: '', tags: '' });
const busy = ref(false);

watch(
  () => props.modelValue,
  (account) => {
    if (account) {
      form.value = {
        group_name: account.group_name || '',
        tags: account.tags || '',
      };
    }
  },
);

async function save() {
  busy.value = true;
  try {
    await data.run(() => api.setMeta(props.modelValue.id, form.value));
    ui.notify('归档信息已更新');
    emit('update:modelValue', null);
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <ModalShell
    :model-value="props.modelValue"
    :title="`归档设置 · ${props.modelValue?.nickname || ''}`"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="form">
      <label>
        <span>分组</span>
        <input v-model="form.group_name" placeholder="例如：头部艺人" />
      </label>
      <label>
        <span>标签（逗号分隔）</span>
        <input v-model="form.tags" placeholder="活跃, 女明星" />
      </label>
    </div>
    <template #footer>
      <button class="btn ghost" @click="emit('update:modelValue', null)">取消</button>
      <button class="btn primary" :disabled="busy" @click="save">{{ busy ? '保存中…' : '保存' }}</button>
    </template>
  </ModalShell>
</template>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form label {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-dim);
}

.form input {
  padding: 9px 12px;
}
</style>
