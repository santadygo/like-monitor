<script setup>
import { ref, watch } from 'vue';
import { api } from '../api/client';
import { compact, number } from '../lib/format';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import ModalShell from './ModalShell.vue';
import AppIcon from './AppIcon.vue';

const props = defineProps({ modelValue: Boolean });
const emit = defineEmits(['update:modelValue']);

const data = useDataStore();
const ui = useUiStore();
const keyword = ref('');
const candidates = ref([]);
const searching = ref(false);
const busy = ref(false);
const form = ref({ input: '', name: '', group_name: '', tags: '' });
const step = ref('search');

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      keyword.value = '';
      candidates.value = [];
      form.value = { input: '', name: '', group_name: '', tags: '' };
      step.value = 'search';
    }
  },
);

async function search() {
  searching.value = true;
  try {
    const result = await api.search(keyword.value.trim());
    candidates.value = result.candidates || [];
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    searching.value = false;
  }
}

function pick(candidate) {
  form.value = {
    input: candidate.sec_uid,
    name: candidate.nickname,
    group_name: '',
    tags: '',
  };
  step.value = 'form';
}

async function submit() {
  busy.value = true;
  try {
    await data.run(() => api.addAccount(form.value));
    ui.notify('账号已添加，正在采集首轮数据');
    emit('update:modelValue', false);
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
    title="添加抖音账号"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="step === 'search'">
      <p class="hint">按昵称搜索抖音账号，或直接粘贴主页链接 / sec_uid。</p>
      <form class="search-row" @submit.prevent="search">
        <input v-model="keyword" placeholder="例如：示例账号一 / https://www.douyin.com/user/..." />
        <button class="btn primary" type="submit" :disabled="searching || !keyword.trim()">
          <AppIcon name="search" :size="15" />{{ searching ? '搜索中…' : '搜索' }}
        </button>
      </form>

      <div v-if="candidates.length" class="candidate-list">
        <button
          v-for="item in candidates"
          :key="item.sec_uid"
          class="candidate"
          :disabled="item.added"
          @click="pick(item)"
        >
          <span class="avatar">{{ item.nickname.slice(0, 1) }}</span>
          <span class="candidate-main">
            <strong>{{ item.nickname }}</strong>
            <small>{{ item.signature || '暂无简介' }}</small>
          </span>
          <span class="candidate-meta mono">
            {{ compact(item.follower_count) }} 粉丝
            <em v-if="item.added">已添加</em>
          </span>
        </button>
      </div>

      <button class="text-link" @click="step = 'form'">我知道 sec_uid / 主页链接，直接录入 →</button>
    </template>

    <template v-else>
      <div class="form-grid">
        <label>
          <span>主页链接或 sec_uid</span>
          <input v-model="form.input" placeholder="https://www.douyin.com/user/..." />
        </label>
        <label>
          <span>显示名称（可选）</span>
          <input v-model="form.name" placeholder="留空则采集后自动识别" />
        </label>
        <label>
          <span>分组（可选）</span>
          <input v-model="form.group_name" placeholder="例如：头部艺人" />
        </label>
        <label>
          <span>标签（可选）</span>
          <input v-model="form.tags" placeholder="逗号分隔" />
        </label>
      </div>
    </template>

    <template #footer>
      <button class="btn ghost" @click="emit('update:modelValue', false)">取消</button>
      <button v-if="step === 'form'" class="btn primary" :disabled="busy || !form.input.trim()" @click="submit">
        {{ busy ? '提交中…' : '加入观测' }}
      </button>
    </template>
  </ModalShell>
</template>

<style scoped>
.hint {
  margin: 0 0 12px;
  color: var(--ink-dim);
  font-size: 12.5px;
}

.search-row {
  display: flex;
  gap: 9px;
}

.search-row input {
  flex: 1;
  padding: 9px 12px;
}

.candidate-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 14px 0;
  max-height: 320px;
  overflow: auto;
}

.candidate {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 10px 12px;
  border-radius: 11px;
  border: 1px solid var(--line);
  background: var(--panel-2);
  text-align: left;
  transition: border-color 0.15s;
}

.candidate:hover:not(:disabled) {
  border-color: rgba(12, 157, 128, 0.45);
}

.candidate:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.avatar {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background: var(--mint-soft);
  color: var(--mint);
  font-weight: 700;
  flex-shrink: 0;
}

.candidate-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.candidate-main strong {
  font-size: 13px;
}

.candidate-main small {
  color: var(--ink-faint);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.candidate-meta {
  font-size: 11px;
  color: var(--ink-dim);
  text-align: right;
}

.candidate-meta em {
  display: block;
  font-style: normal;
  color: var(--amber);
}

.text-link {
  color: var(--blue);
  font-size: 12.5px;
  padding: 4px 0;
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-grid label {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-dim);
}

.form-grid label:first-child {
  grid-column: 1 / -1;
}

.form-grid input {
  padding: 9px 12px;
}
</style>
