<script setup lang="ts">
// Getting from no lineup to one, without a file to write: pick one model for every seat,
// try it, use it. Lineup files already in the data folder are offered below it.
import { computed, onMounted, ref, shallowRef } from 'vue'
import { ApiError } from '../api/problem'
import { useSettingsStore } from '../stores/settings'
import { useSystemStore, type ModelTestResult } from '../stores/system'
import PButton from '../ui/PButton.vue'
import PSelect from '../ui/PSelect.vue'
import { choiceOptions, type ModelChoice } from './lineupEdit'

const settings = useSettingsStore()
const system = useSystemStore()
const models = shallowRef<ModelChoice[]>([])
const errors = shallowRef<string[]>([])
const route = ref('')
const context = ref<number | null>(null)
const busy = ref<string | null>(null)
const tried = shallowRef<ModelTestResult | null>(null)
const failure = ref<string | null>(null)

const options = computed(() => choiceOptions(models.value))
const chosen = computed(() => models.value.find((m) => m.route === route.value) ?? null)
const files = computed(() => system.lineups.filter((l) => l.valid && !l.active))
const broken = computed(() => system.lineups.filter((l) => !l.valid))
const unasked = computed(() => system.sources.some((s) => s.kind === 'agent' && s.state === 'unchecked'))

async function act(id: string, task: () => Promise<void>): Promise<void> {
  busy.value = id
  failure.value = null
  try {
    await task()
  } catch (cause) {
    if (!(cause instanceof ApiError)) throw cause
    const more = cause.problem.errors
    failure.value = [cause.detail ?? cause.message, ...(Array.isArray(more) ? more.map(String) : [])].join(' ')
  } finally {
    busy.value = null
  }
}

function read(fresh: boolean): Promise<void> {
  return act('read', async () => {
    const found = await settings.lineupChoices(fresh)
    models.value = found.models
    errors.value = found.errors ?? []
    if (fresh) await system.load()
    if (!chosen.value) route.value = ''
  })
}

function pick(next: string): void {
  route.value = next
  tried.value = null
  context.value = chosen.value?.context_window ?? null
}

onMounted(() => void read(false))
</script>

<template>
  <div class="choose">
    <template v-if="models.length">
      <PSelect :model-value="route" :options="options" label="Model for every seat" placeholder="Choose a model for every seat…" @update:model-value="pick" />
      <template v-if="chosen">
        <p v-if="chosen.locality === 'cloud'" class="say">This is a cloud model: every document a seat reads goes to its provider.</p>
        <p v-else class="say">It runs {{ chosen.locality === 'local' ? 'on this machine' : 'on your network' }}, so your documents stay there.</p>
        <label v-if="chosen.kind === 'server'" class="window">
          <span>Context, in tokens</span>
          <input v-model.number="context" class="pn-input pn-num" type="number" min="4096" step="1024" placeholder="Not stated" />
          <span class="pn-faint">How much text the model reads at once. Correct it if your server loaded the model with less.</span>
        </label>
        <p v-if="tried" :class="tried.ok ? 'say' : 'err'" role="status">
          <template v-if="tried.ok">It answered in {{ tried.seconds }} s.</template>
          <template v-else>It did not answer: {{ tried.error }}</template>
        </p>
      </template>
      <div class="acts">
        <PButton variant="primary" :disabled="!chosen || busy !== null" :loading="busy === 'use'" @click="act('use', () => settings.useOneModel(route, context || null))">Use it for every seat</PButton>
        <PButton :disabled="!chosen || busy !== null" :loading="busy === 'try'" @click="act('try', async () => { tried = await system.testModel(route) })">Try it</PButton>
      </div>
    </template>
    <p v-else-if="busy === 'read'" class="pn-muted">Reading which models there are…</p>
    <p v-else class="say">No server or agent has offered a model yet. <RouterLink to="/settings/connections">Connect one</RouterLink>.</p>

    <p v-if="unasked || !models.length" class="more">
      <PButton size="sm" variant="ghost" icon="refresh" :loading="busy === 'read'" @click="read(true)">Ask the servers and agents again</PButton>
    </p>
    <ul v-if="errors.length" class="notes"><li v-for="e in errors" :key="e">{{ e }}</li></ul>
    <p v-if="failure" class="err" role="alert">{{ failure }}</p>

    <div v-if="files.length" class="files">
      <p class="pn-label">Or use a lineup file from your data folder</p>
      <p v-for="l in files" :key="l.name" class="file">
        <b class="pn-mono">{{ l.name }}</b>
        <span class="pn-muted">{{ l.roles?.length ?? 0 }} seats</span>
        <PButton size="sm" :loading="busy === l.name" :disabled="busy !== null" @click="act(l.name, () => settings.activateLineup(l.name))">Use {{ l.name }}</PButton>
      </p>
    </div>
    <p v-for="l in broken" :key="l.name" class="err"><b class="pn-mono">{{ l.name }}</b> cannot be used: {{ l.error }}</p>
  </div>
</template>

<style scoped>
.choose {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-3);
  max-width: 62ch;
  text-align: left;
}

.choose p {
  margin: 0;
}

.say {
  color: var(--pn-text-muted);
}

.window {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-3);
  font-size: var(--pn-text-sm);
}

.window input {
  width: 9rem;
}

.acts,
.file {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-3);
}

.files {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-2);
  padding-top: var(--pn-space-3);
  border-top: 1px solid var(--pn-border);
}

.notes {
  margin: 0;
  padding-left: var(--pn-space-5);
  color: var(--pn-text-muted);
  font-size: var(--pn-text-sm);
}

.err {
  color: var(--pn-danger);
}
</style>
