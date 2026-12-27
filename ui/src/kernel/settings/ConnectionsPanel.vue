<script setup lang="ts">
// Settings › Connections: where models come from. Coding agents this machine is signed in
// to, reached through their own programs, and OpenAI-compatible model servers. Each row
// says how it stood when it was last asked, with the one thing to do when it is not ready.
import { computed, onMounted, ref, shallowRef } from 'vue'
import { ApiError } from '../api/problem'
import { useSystemStore, type LocalServer } from '../stores/system'
import { useToastsStore } from '../stores/toasts'
import PButton from '../ui/PButton.vue'
import PEmpty from '../ui/PEmpty.vue'
import PField from '../ui/PField.vue'
import PIcon from '../ui/PIcon.vue'
import PStatus from '../ui/PStatus.vue'
import { STANDING, whereOf, WHERE_LABEL, type AgentView, type ServerView } from './adapters'
import CopyCommand from './CopyCommand.vue'
import SettingsGroup from './SettingsGroup.vue'
import SettingsHead from './SettingsHead.vue'

const system = useSystemStore()
const toasts = useToastsStore()
const servers = computed(() => system.connections?.servers ?? [])
const agents = computed(() => system.connections?.agents ?? [])
const found = shallowRef<LocalServer[] | null>(null)
const busy = ref<string | null>(null)
const removing = ref<string | null>(null)
const draft = ref({ name: '', url: '', key: '' })
const error = ref<string | null>(null)

const plural = (n: number) => `${n} ${n === 1 ? 'model' : 'models'}`
const slug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)

function said(cause: unknown): string {
  if (!(cause instanceof ApiError)) return String(cause)
  const errors = cause.problem.errors
  return [cause.detail ?? cause.message, ...(Array.isArray(errors) ? errors.map(String) : [])].join(' ')
}

function say(s: ServerView | AgentView): string {
  if (s.state === 'ready') return s.models ? `It offers ${plural(s.models)}.` : 'It answered, but offers no model. Load one in the server, then check again.'
  if (s.state === 'off') return 'Seats cannot use it until you switch it on.'
  if (s.state === 'unchecked') return 'It has not been asked for its models yet.'
  if (s.state === 'missing') return 'It is not installed on this machine.'
  if (s.state === 'signed_out') return 'It is installed but not signed in. Sign in from a terminal, then ask again:'
  return s.detail ?? 'It did not answer.'
}

/** Runs one change; a failure is said where it was asked for. */
async function act(id: string, task: () => Promise<void>, inline = false): Promise<boolean> {
  busy.value = id
  error.value = null
  try {
    await task()
    return true
  } catch (cause) {
    if (inline) error.value = said(cause)
    else toasts.push(said(cause), 'bad')
    return false
  } finally {
    busy.value = null
  }
}

async function look(): Promise<void> {
  await act('look', async () => {
    found.value = await system.findLocal()
  })
}

async function connect(id: string, name: string, url: string, key: string | null, inline = false): Promise<void> {
  const added = await act('add', () => system.saveServer(id, { name, url, api_key: key, api_key_env: '', enabled: true }), inline)
  if (!added) return
  found.value = found.value?.filter((s) => s.url !== url) ?? null
  const now = servers.value.find((s) => s.id === id)
  toasts.push(now?.state === 'ready' ? `${name} answered: ${plural(now.models ?? 0)}` : `${name} was added, but it did not answer`, now?.state === 'ready' ? 'ok' : 'bad', { actor: 'machine' })
}

async function add(): Promise<void> {
  const d = draft.value
  const id = slug(d.name)
  if (servers.value.some((s) => s.id === id)) {
    error.value = `There is a server called ${d.name.trim()} already. Choose another name.`
    return
  }
  await connect(id, d.name.trim(), d.url.trim(), d.key.trim() || null, true)
  if (!error.value) draft.value = { name: '', url: '', key: '' }
}

function toggle(s: ServerView): Promise<boolean> {
  return act(s.id, () => system.saveServer(s.id, { name: s.name, url: s.url, api_key: null, api_key_env: s.api_key_env, enabled: !s.enabled }))
}

async function remove(s: ServerView): Promise<void> {
  if (await act(s.id, () => system.removeServer(s.id))) toasts.push(`Removed ${s.name}`)
  removing.value = null
}

onMounted(() => {
  if (!servers.value.length) void look()
})
</script>

<template>
  <section class="set-panel" aria-labelledby="set-connections-h">
    <SettingsHead section="connections">
      <template #meta>
        <span class="pn-num">{{ system.ready.length ? `${system.ready.length} ready, ${plural(system.ready.reduce((n, s) => n + s.models, 0))}` : 'Nothing is ready yet' }}</span>
      </template>
      <template #actions>
        <PButton size="sm" icon="refresh" :loading="system.checking" @click="act('check', () => system.check(true))">Ask them all again</PButton>
      </template>
    </SettingsHead>

    <SettingsGroup title="Coding agents" :count="agents.length" lede="Programs installed here that you are signed in to. PanReview starts them and uses your own plan; what a seat reads goes to the provider. As a seat an agent gets no tools and an empty folder.">
      <ul class="pn-rows">
        <li v-for="a in agents" :key="a.id" class="row">
          <div class="line">
            <span class="where"><PIcon :name="a.locality === 'cloud' ? 'cloud' : 'server'" :size="14" />{{ WHERE_LABEL[whereOf(a.locality)] }}</span>
            <b class="name">{{ a.name }}</b>
            <PStatus :status="STANDING[a.state].status" :label="STANDING[a.state].label" />
          </div>
          <p class="say">{{ say(a) }}</p>
          <CopyCommand v-if="a.state === 'signed_out' && a.sign_in" class="under" :command="a.sign_in" label="the sign-in command" />
        </li>
      </ul>
      <p v-if="agents.some((a) => a.state === 'unchecked')" class="foot">
        <PButton size="sm" :loading="system.checking" @click="act('check', () => system.check(true))">Ask the agents for their models</PButton>
        <span class="pn-faint">This starts each installed agent for a few seconds.</span>
      </p>
    </SettingsGroup>

    <SettingsGroup title="Model servers" :count="servers.length" lede="LM Studio, Ollama, vLLM, a gateway such as LiteLLM, or any provider with an OpenAI-compatible address and a key.">
      <PEmpty v-if="!servers.length" title="No model server yet" icon="server">Add one below. A server on this machine or your network keeps your documents there.</PEmpty>
      <ul v-else class="pn-rows">
        <li v-for="s in servers" :key="s.id" :class="['row', { off: !s.enabled }]">
          <div class="line">
            <span class="where"><PIcon :name="s.locality === 'cloud' ? 'cloud' : 'server'" :size="14" />{{ WHERE_LABEL[whereOf(s.locality)] }}</span>
            <b class="name">{{ s.name }}</b>
            <PStatus :status="STANDING[s.state].status" :label="STANDING[s.state].label" />
            <label v-if="s.editable" class="sw">
              <input class="pn-switch" type="checkbox" :checked="s.enabled" :disabled="busy !== null" @change="void toggle(s)" />
              <span class="pn-sr-only">Use {{ s.name }}</span>
            </label>
          </div>
          <p class="say">{{ say(s) }}</p>
          <p class="facts">
            <span class="pn-mono">{{ s.url }}</span>
            <span>{{ s.has_key ? 'Key set' : 'No key' }}</span>
            <span v-if="!s.editable">Set by <span class="pn-mono">LLM_BASE_URL</span></span>
            <template v-else-if="removing === s.id">
              <PButton size="sm" variant="ghost" :loading="busy === s.id" @click="remove(s)">Remove {{ s.name }} and its key</PButton>
              <PButton size="sm" variant="ghost" @click="removing = null">Keep it</PButton>
            </template>
            <button v-else type="button" class="quiet" @click="removing = s.id">Remove</button>
          </p>
        </li>
      </ul>
    </SettingsGroup>

    <SettingsGroup title="Add a model server" lede="Adding it asks it for its models once. The key stays in the settings file on this machine and is never shown again.">
      <template #actions>
        <PButton size="sm" icon="search" :loading="busy === 'look'" @click="look">Look on this machine</PButton>
      </template>
      <ul v-if="found?.length" class="pn-rows">
        <li v-for="s in found" :key="s.url" class="line found">
          <b class="name">{{ s.name }}</b>
          <span class="pn-mono pn-muted">{{ s.url }}</span>
          <span class="pn-muted pn-num">{{ plural(s.models) }}</span>
          <PButton size="sm" variant="primary" :loading="busy === 'add'" @click="connect(s.id, s.name, s.url, null)">Add {{ s.name }}</PButton>
        </li>
      </ul>
      <p v-else-if="found" class="pn-muted">No other model server answers on this machine.</p>
      <form class="add pn-yours" @submit.prevent="add">
        <PField v-slot="{ id }" label="Name" hint="What you call it. It starts every route, as in desk/model.">
          <input :id="id" v-model="draft.name" class="pn-input" required maxlength="80" placeholder="Desk" />
        </PField>
        <PField v-slot="{ id }" label="Address" hint="Usually ends in /v1.">
          <input :id="id" v-model="draft.url" class="pn-input pn-mono" required type="url" placeholder="http://192.168.1.20:1234/v1" />
        </PField>
        <PField v-slot="{ id }" label="Key" optional hint="Leave it empty for a server that asks for none.">
          <input :id="id" v-model="draft.key" class="pn-input pn-mono" type="password" autocomplete="off" />
        </PField>
        <div class="acts">
          <p v-if="error" class="err" role="alert">Not added: {{ error }}</p>
          <PButton type="submit" variant="primary" icon="plus" :loading="busy === 'add'">Add server</PButton>
        </div>
      </form>
    </SettingsGroup>
  </section>
</template>

<style scoped>
.row {
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  padding: var(--pn-space-4) 0;
}

.line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-4);
}

.found {
  padding: var(--pn-space-3) 0;
}

.where {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  width: 128px;
  color: var(--pn-text-muted);
  font-size: var(--pn-text-xs);
  font-weight: 550;
}

.name {
  flex: 1 1 140px;
  font-weight: 600;
}

.off .name {
  color: var(--pn-text-muted);
}

.sw {
  display: inline-flex;
}

.say,
.facts,
.under {
  margin-left: calc(128px + var(--pn-space-4));
}

.say {
  color: var(--pn-text-muted);
  overflow-wrap: anywhere;
}

.facts,
.foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-1) var(--pn-space-4);
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
}

.quiet {
  padding: 0;
  border: 0;
  background: none;
  color: var(--pn-text-muted);
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.add {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--pn-space-4) var(--pn-space-5);
  padding: var(--pn-space-5);
}

.acts {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--pn-space-3);
}

.err {
  flex: 1;
  color: var(--pn-danger);
  font-size: var(--pn-text-sm);
}

@container shell-main (max-width: 640px) {
  .where {
    width: auto;
  }

  .say,
  .facts,
  .under {
    margin-left: 0;
  }

  .add {
    grid-template-columns: minmax(0, 1fr);
    padding: var(--pn-space-4);
  }
}
</style>
