import { createApp } from 'vue';
import { createPinia } from 'pinia';
import router from './router';
import App from './App.vue';
import { useDataStore } from './stores/data';
import './styles/tokens.css';
import './styles/base.css';

const app = createApp(App);
app.use(createPinia());
app.use(router);
router.afterEach((to) => {
  document.title = `${to.meta.title || '数据面板'} · panel-metrics`;
});
app.mount('#app');
useDataStore().bootstrap();

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', async () => {
    try {
      navigator.serviceWorker.addEventListener('message', (event) => {
        if (event.data?.type === 'APP_UPDATED') {
          window.dispatchEvent(new Event('panel-metrics:update-ready'));
        }
      });
      const registration = await navigator.serviceWorker.register('./sw.js');
      const checkForUpdate = () => registration.update().catch(() => {});
      checkForUpdate();
      window.addEventListener('focus', checkForUpdate, { passive: true });
      window.addEventListener('online', checkForUpdate, { passive: true });
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') checkForUpdate();
      });
    } catch (error) {
      console.warn('离线服务注册失败', error);
    }
  });
}
