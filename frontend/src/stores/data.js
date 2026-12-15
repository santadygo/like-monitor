import { ref, computed } from 'vue';
import { defineStore } from 'pinia';
import { api, isReadonly } from '../api/client';

export const useDataStore = defineStore('data', () => {
  const overview = ref(null);
  const insights = ref(null);
  const compare = ref(null);
  const highlights = ref(null);
  const loading = ref(true);
  const refreshing = ref(false);
  const working = ref(false);
  const error = ref('');
  let inFlight = null;

  const accounts = computed(() => overview.value?.accounts || []);
  const collector = computed(() => overview.value?.collector || {});
  const health = computed(() => overview.value?.health || {});
  const groups = computed(() => overview.value?.groups || []);
  const readonly = computed(() => isReadonly || overview.value?.github?.source === 'pwa');

  async function pull() {
    if (isReadonly && window.PanelStaticApi) await window.PanelStaticApi.refresh();
    const compareHours = compare.value?.window_hours || 24;
    const insightHours = insights.value?.timeline?.hours || 24;
    const [state, insight, ranking, highlight] = await Promise.all([
      api.overview(),
      api.insights(insightHours),
      api.compare(compareHours),
      api.highlights(),
    ]);
    overview.value = state;
    insights.value = insight;
    compare.value = ranking;
    highlights.value = highlight;
  }

  async function bootstrap() {
    loading.value = true;
    error.value = '';
    try {
      await pull();
    } catch (cause) {
      error.value = cause.message;
    } finally {
      loading.value = false;
    }
  }

  async function refresh() {
    if (inFlight) return inFlight;
    refreshing.value = true;
    inFlight = (async () => {
      try {
        await pull();
        error.value = '';
      } catch (cause) {
        error.value = cause.message;
      } finally {
        refreshing.value = false;
        inFlight = null;
      }
    })();
    return inFlight;
  }

  async function run(action) {
    working.value = true;
    try {
      const result = await action();
      await refresh();
      return result;
    } finally {
      working.value = false;
    }
  }

  async function loadInsights(hours) {
    insights.value = await api.insights(hours);
    return insights.value;
  }

  async function loadCompare(hours) {
    compare.value = await api.compare(hours);
    return compare.value;
  }

  return {
    overview, insights, compare, highlights,
    loading, refreshing, working, error,
    accounts, collector, health, groups, readonly,
    bootstrap, refresh, run, loadInsights, loadCompare,
  };
});
