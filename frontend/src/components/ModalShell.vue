<script setup>
import AppIcon from './AppIcon.vue';

const props = defineProps({
  modelValue: { type: [Object, Boolean], default: null },
  title: { type: String, default: '' },
  wide: { type: Boolean, default: false },
});
const emit = defineEmits(['update:modelValue']);
function close() {
  emit('update:modelValue', null);
}
</script>

<template>
  <Teleport to="body">
    <div v-if="props.modelValue" class="overlay" @click.self="close">
      <div class="modal" :class="{ wide: props.wide }" role="dialog" :aria-label="props.title">
        <header class="modal-head">
          <h3>{{ props.title }}</h3>
          <button class="icon-btn" aria-label="关闭" @click="close"><AppIcon name="close" :size="16" /></button>
        </header>
        <div class="modal-body">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="modal-foot">
          <slot name="footer" />
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.overlay {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgba(23, 43, 77, 0.42);
  backdrop-filter: blur(6px);
}

.modal {
  width: min(460px, 100%);
  max-height: min(84vh, 780px);
  overflow: auto;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow);
}

.modal.wide {
  width: min(680px, 100%);
}

.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 18px 10px;
}

.modal-head h3 {
  margin: 0;
  font-size: 15px;
}

.modal-body {
  padding: 6px 18px 18px;
}

.modal-foot {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 12px 18px 18px;
}
</style>
