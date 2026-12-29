<template>
  <Teleport to="body">
    <div class="tutorial-backdrop" @click.self="$emit('close')">
      <section
        ref="panel"
        class="tutorial-dialog"
        role="dialog"
        aria-modal="true"
        :aria-label="label"
        tabindex="-1"
        @keydown.esc.stop.prevent="$emit('close')"
        @keydown.tab="trapFocus"
      >
        <slot />
      </section>
    </div>
  </Teleport>
</template>
<script setup>
import { onMounted, onBeforeUnmount, ref } from "vue";
defineProps({ label: { type: String, required: true } });
defineEmits(["close"]);
const panel = ref(null);
let previousFocus, previousOverflow;
function trapFocus(event) {
  const elements = [
    ...panel.value.querySelectorAll(
      'button:not(:disabled), a[href], input, select, video, [tabindex="0"]',
    ),
  ].filter((el) => el.getClientRects().length);
  const first = elements[0],
    last = elements.at(-1);
  if (!first) {
    event.preventDefault();
    panel.value.focus();
    return;
  }
  if (
    event.shiftKey &&
    (document.activeElement === first || document.activeElement === panel.value)
  ) {
    event.preventDefault();
    last.focus();
  } else if (
    !event.shiftKey &&
    (document.activeElement === last || document.activeElement === panel.value)
  ) {
    event.preventDefault();
    first.focus();
  }
}
onMounted(() => {
  previousFocus = document.activeElement;
  previousOverflow = document.body.style.overflow;
  document.body.style.overflow = "hidden";
  panel.value.focus();
});
onBeforeUnmount(() => {
  document.body.style.overflow = previousOverflow;
  previousFocus?.focus?.();
});
</script>
<style scoped>
.tutorial-backdrop {
  position: fixed;
  inset: 0;
  z-index: 5000;
  background: rgb(15 23 42 / 0.55);
  backdrop-filter: blur(5px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.tutorial-dialog {
  width: min(1100px, 100%);
  max-height: calc(100dvh - 48px);
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 20px;
  background: #f8faff;
  box-shadow: 0 24px 80px #0f172a40;
  outline: none;
}
@media (max-width: 600px) {
  .tutorial-backdrop {
    padding: 10px;
  }
  .tutorial-dialog {
    max-height: calc(100dvh - 20px);
    border-radius: 14px;
  }
}
</style>
