<script setup lang="ts">
// Which coding agent, on which of its models, writes the next edit.
import { computed, onMounted, ref } from 'vue'
import PButton from '../../kernel/ui/PButton.vue'
import PSelect from '../../kernel/ui/PSelect.vue'
import { useWriteStore } from './store'

defineProps<{ disabled?: boolean }>()
const write = useWriteStore()
const options = computed(() => write.agents.map((m) => ({ value: m.route, label: m.route })))
const asking = ref(false)
const failure = ref<string | null>(null)

async function load(fresh: boolean): Promise<void> {
  asking.value = true
  failure.value = null
  try {
    await write.loadAgents(fresh)
  } catch (cause) {
    failure.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    asking.value = false
  }
}

onMounted(() => void load(false))
</script>

<template>
  <div class="writer">
    <PSelect v-if="options.length" v-model="write.route" label="Writer" :options="options" :disabled="disabled" />
    <p v-else-if="!asking" class="none">
      An edit needs a coding agent signed in on this machine: Claude Code, Codex, GitHub Copilot or Antigravity.
      <RouterLink to="/settings/connections">Connections</RouterLink> says how each stands.
    </p>
    <PButton v-if="!options.length" size="sm" icon="refresh" :loading="asking" @click="load(true)">Ask the agents</PButton>
    <p v-if="failure" class="none" role="alert">{{ failure }}</p>
  </div>
</template>

<style scoped>
.writer {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--pn-space-2);
  max-width: 34rem;
}

.none {
  margin: 0;
  color: var(--pn-text-muted);
  font-size: var(--pn-text-sm);
}
</style>
