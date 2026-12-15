<script setup>
import { onMounted, onUnmounted, ref } from 'vue';
import { RouterView } from 'vue-router';
import { useDataStore } from './stores/data';
import { useUiStore } from './stores/ui';
import SideNav from './components/SideNav.vue';
import TopBar from './components/TopBar.vue';
import TabBar from './components/TabBar.vue';
import AddAccountDialog from './components/AddAccountDialog.vue';
import MetaDialog from './components/MetaDialog.vue';
import VideoDialog from './components/VideoDialog.vue';
import ConfirmDialog from './components/ConfirmDialog.vue';

const data = useDataStore();
const ui = useUiStore();
const updateReady = ref(false);
const showUpdate = () => {
  updateReady.value = true;
};
// 模板里不能直接引用 window（不在 Vue 白名单内），必须在此绑定。
const reloadApp = () => window.location.reload();
onMounted(() => window.addEventListener('panel-metrics:update-ready', showUpdate));
onUnmounted(() => window.removeEventListener('panel-metrics:update-ready', showUpdate));
</script>

<template>
  <div class="shell">
    <SideNav />
    <div class="shell-main">
      <TopBar />
      <div v-if="updateReady" class="update-bar">
        <span>新版已就绪，刷新后即可使用最新界面与数据。</span>
        <button class="btn compact primary" @click="reloadApp">刷新使用新版</button>
      </div>
      <div v-if="data.error" class="error-bar">
        <span>{{ data.error }}</span>
        <button class="btn compact" @click="data.refresh()">重试</button>
      </div>
      <main class="shell-content">
        <RouterView v-if="!data.loading" />
        <div v-else class="boot">
          <span class="boot-ring" />
          <p>正在接入观测数据…</p>
        </div>
      </main>
    </div>

    <AddAccountDialog v-model="ui.addOpen" />
    <MetaDialog v-model="ui.metaAccount" />
    <VideoDialog v-model="ui.videoDetail" />
    <ConfirmDialog />
    <TabBar />
    <Transition name="toast">
      <div v-if="ui.toast" class="toast" :class="ui.toast.tone" role="status">
        {{ ui.toast.message }}
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  min-height: 100vh;
}

.shell-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.shell-content {
  flex: 1;
  padding: 16px 22px 40px;
  max-width: 1600px;
  width: 100%;
  margin: 0 auto;
}

.update-bar,
.error-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 26px;
  font-size: 12.5px;
}

.update-bar {
  background: var(--mint-soft);
  color: var(--mint);
  border-bottom: 1px solid rgba(12, 157, 128, 0.25);
}

.error-bar {
  background: var(--danger-soft);
  color: var(--danger);
  border-bottom: 1px solid rgba(221, 60, 79, 0.25);
}

.boot {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  min-height: 52vh;
  color: var(--ink-faint);
}

.boot-ring {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  border: 3px solid var(--line-strong);
  border-top-color: var(--mint);
  animation: spin 0.9s linear infinite;
}

.toast {
  position: fixed;
  right: 26px;
  bottom: 26px;
  z-index: 80;
  padding: 11px 18px;
  border-radius: 12px;
  background: var(--panel-3);
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow);
  font-size: 13px;
}

.toast.success {
  border-color: rgba(12, 157, 128, 0.5);
  color: var(--mint);
}

.toast.error {
  border-color: rgba(221, 60, 79, 0.5);
  color: var(--danger);
}

.toast-enter-active,
.toast-leave-active {
  transition: opacity 0.22s, transform 0.22s;
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

@media (max-width: 900px) {
  .shell-content {
    padding: 14px 14px calc(84px + env(safe-area-inset-bottom, 0px));
  }

  .toast {
    right: 14px;
    left: 14px;
    bottom: calc(74px + env(safe-area-inset-bottom, 0px));
  }
}
</style>
