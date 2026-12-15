import { ref } from 'vue';
import { defineStore } from 'pinia';

export const useUiStore = defineStore('ui', () => {
  const toast = ref(null);
  const addOpen = ref(false);
  const metaAccount = ref(null);
  const videoDetail = ref(null);
  const confirmState = ref(null);
  let timer;

  function notify(message, tone = 'success') {
    clearTimeout(timer);
    toast.value = { message, tone };
    timer = setTimeout(() => {
      toast.value = null;
    }, 3600);
  }

  function confirm(options) {
    confirmState.value = options;
    return new Promise((resolve) => {
      confirmState.value.resolve = resolve;
    });
  }

  function settle(value) {
    confirmState.value?.resolve?.(value);
    confirmState.value = null;
  }

  return { toast, addOpen, metaAccount, videoDetail, confirmState, notify, confirm, settle };
});
