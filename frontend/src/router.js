import { createRouter, createWebHashHistory } from 'vue-router';
import { isReadonly } from './api/client';

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', name: 'overview', component: () => import('./pages/OverviewPage.vue'), meta: { title: '总览' } },
    { path: '/analysis/:id?', name: 'analysis', component: () => import('./pages/AnalysisPage.vue'), meta: { title: '分析' } },
    { path: '/signals', name: 'signals', component: () => import('./pages/SignalsPage.vue'), meta: { title: '信号' } },
    { path: '/reports', name: 'reports', component: () => import('./pages/ReportsPage.vue'), meta: { title: '报告' } },
    { path: '/xhs', name: 'xhs', component: () => import('./pages/XhsPage.vue'), meta: { title: '总览' } },
    { path: '/settings', name: 'settings', component: () => import('./pages/SettingsPage.vue'), meta: { title: '设置' } },
    { path: '/trends', redirect: '/analysis' },
    { path: '/compare', redirect: '/analysis' },
    { path: '/accounts', redirect: '/analysis' },
    { path: '/accounts/:id', redirect: (to) => `/analysis/${to.params.id}` },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior() {
    return { top: 0 };
  },
});

router.beforeEach((to) => {
  if (to.name === 'settings' && isReadonly) return { name: 'overview' };
  if (to.name === 'xhs' && isReadonly) return { name: 'overview' };
});

export default router;
