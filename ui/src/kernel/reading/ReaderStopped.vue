<script setup lang="ts">
// Before the first question: when the reader seat's model cannot answer, the panel says so
// with the one thing to do.
import { computed } from 'vue'
import { seatTrouble } from '../settings/adapters'
import { useSystemStore } from '../stores/system'
import PButton from '../ui/PButton.vue'

const props = defineProps<{ model: string | null }>()
const system = useSystemStore()
const stopped = computed(() => {
  const seat = system.lineup?.roles.find((r) => r.route === props.model || r.modelKey === props.model)
  return seat ? seatTrouble([seat.route], system.sources) : null
})
</script>

<template>
  <div v-if="stopped" class="stopped" role="status">
    <p><b>The reader cannot answer yet.</b> {{ stopped.why }}</p>
    <PButton size="sm" variant="ghost" icon="settings" :to="stopped.to">{{ stopped.action }}</PButton>
  </div>
</template>

<style scoped>
.stopped {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--pn-space-1);
  margin: 0 var(--pn-space-1) var(--pn-space-2);
  padding: var(--pn-space-2) var(--pn-space-3);
  border-left: 2px solid var(--pn-warn);
  background: var(--pn-warn-soft);
}

.stopped p {
  margin: 0;
  color: var(--pn-text-muted);
  font-size: var(--pn-text-sm);
  line-height: 1.5;
}

.stopped b {
  color: var(--pn-text);
  font-weight: 600;
}
</style>
