<script setup lang="ts">
// Settings › Readiness: whether every seat can reach its model. What waits on you leads as
// the one decision, with why; then each server and agent the lineup uses, and figure
// reading, as ruled rows in plain words with what was said folded underneath.
import { computed, ref } from 'vue'
import { ApiError } from '../api/problem'
import { useSystemStore } from '../stores/system'
import { useToastsStore } from '../stores/toasts'
import PButton from '../ui/PButton.vue'
import PDecision from '../ui/PDecision.vue'
import PStatus from '../ui/PStatus.vue'
import PWorking from '../ui/PWorking.vue'
import { formatWhen } from '../ui/status'
import { lineupSources, modelName, STANDING, WHERE_LABEL } from './adapters'
import SettingsGroup from './SettingsGroup.vue'
import SettingsHead from './SettingsHead.vue'

const system = useSystemStore()
const toasts = useToastsStore()

const checking = computed(() => system.status === 'loading' || system.checking)

interface Check {
  id: string
  name: string
  where: string | null
  detail: string
  status: string
  statusLabel: string
  raw: string | null
}

const checks = computed<Check[]>(() => {
  const out = lineupSources(system.lineup, system.sources).map((n): Check => {
    const seats = n.models.reduce((sum, m) => sum + m.roles.length, 0)
    const standing = n.source ? STANDING[n.source.state] : { status: 'failed', label: 'Not in Settings' }
    return {
      id: `source:${n.source?.id ?? ''}`,
      name: n.source?.name ?? 'No source',
      where: WHERE_LABEL[n.where],
      detail: `Runs ${n.models.map((m) => m.name).join(', ')} for ${seats} ${seats === 1 ? 'seat' : 'seats'}.`,
      status: standing.status,
      statusLabel: standing.label,
      raw: [n.source?.detail, ...n.models.map((m) => m.route)].filter(Boolean).join('\n'),
    }
  })
  const vision = system.lineup?.roles.find((r) => r.role === 'vision')?.route ?? null
  out.push({
    id: 'vision',
    name: 'Figure reading',
    where: null,
    detail: vision ? `${modelName(vision)} describes figures and equations as sources come in.` : 'No vision seat in the lineup, so figures keep a placeholder.',
    status: vision ? 'ready' : 'skipped',
    statusLabel: vision ? 'Ready' : 'Not set up',
    raw: vision,
  })
  return out
})

const unasked = computed(() => checks.value.filter((c) => c.status === 'pending'))

const decision = computed(() => {
  if (system.lineup) return system.trouble ? { state: 'blocked' as const, ...system.trouble } : null
  return system.ready.length
    ? { state: 'waiting' as const, title: 'Choose a model', why: 'A model is ready, and no seat uses it yet.', to: '/settings/models', action: 'Choose a model' }
    : { state: 'waiting' as const, title: 'Connect a model', why: 'No server or agent has offered a model yet, so nothing can run.', to: '/settings/connections', action: 'Open connections' }
})

const lastChecked = computed(() => {
  if (!system.checkedAt) return 'not yet'
  const d = new Date(system.checkedAt)
  if (Number.isNaN(d.getTime())) return formatWhen(system.checkedAt)
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
})

/** What the last Check again changed, in a few words; empty until one is asked for. */
const outcome = ref('')

async function checkAgain(): Promise<void> {
  const before = new Map(checks.value.map((c) => [c.id, c.statusLabel]))
  outcome.value = ''
  try {
    await system.check(system.sources.some((x) => x.kind === 'agent'))
  } catch (cause) {
    toasts.push(cause instanceof ApiError ? (cause.detail ?? cause.message) : String(cause), 'bad')
    return
  }
  const moved = checks.value.filter((c) => before.get(c.id) !== c.statusLabel)
  const [one] = moved
  outcome.value = !one
    ? 'Nothing changed'
    : moved.length > 1
      ? `${moved.length} checks changed`
      : `${one.name}: ${before.has(one.id) ? `now ${one.statusLabel.toLowerCase()}` : 'new'}`
}
</script>

<template>
  <section class="set-panel" aria-labelledby="set-readiness-h">
    <SettingsHead section="readiness">
      <template #meta>
        <span>Last checked <span class="pn-mono">{{ lastChecked }}</span><span role="status" class="outcome">{{ outcome && ` · ${outcome}` }}</span></span>
        <RouterLink to="/setup">Open the setup guide</RouterLink>
      </template>
      <template #actions>
        <PButton :variant="decision ? 'secondary' : 'primary'" icon="refresh" :loading="checking" @click="checkAgain">Check again</PButton>
      </template>
    </SettingsHead>

    <PWorking v-if="checking" label="Asking each server and agent" phase="Checking" />
    <PDecision v-else-if="decision" :title="decision.title" :state="decision.state">
      {{ decision.why }}
      <template #primary>
        <PButton variant="primary" :to="decision.to">{{ decision.action }}</PButton>
      </template>
    </PDecision>
    <p v-else class="verdict">
      <PStatus v-if="unasked.length" status="pending" label="Not asked yet" />
      <PStatus v-else status="ready" label="Every seat has its model" />
      <span class="pn-muted">{{ unasked.length ? 'Check again asks each server and agent for its models.' : 'Nothing here waits on you.' }}</span>
    </p>

    <SettingsGroup title="Checks" :count="checks.length" lede="What the machines answered, in plain words. Open a row for what the server said.">
      <ul class="pn-rows">
        <li v-for="c in checks" :key="c.id" :class="['check', `is-${c.status}`]">
          <span class="pn-sign pn-sign--pencil" aria-hidden="true" />
          <div class="what">
            <p class="name">
              <b>{{ c.name }}</b>
              <span v-if="c.where" class="where">{{ c.where }}</span>
            </p>
            <p class="detail">{{ c.detail }}</p>
            <details v-if="c.raw" class="raw">
              <summary>Its routes, and what it said</summary>
              <pre class="pn-mono">{{ c.raw }}</pre>
            </details>
          </div>
          <PStatus :status="c.status" :label="c.statusLabel" class="state" />
        </li>
      </ul>
    </SettingsGroup>
  </section>
</template>

<style scoped>
/* The head's conclusion: it sits under the head's rule, not between sections. */
.verdict {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-4);
  margin-top: calc(var(--pn-space-4) - var(--pn-space-7));
  font-size: var(--pn-text-sm);
}

.check {
  align-items: flex-start;
  padding: var(--pn-space-4) 0;
}

.check > .pn-sign {
  margin-top: 5px;
}

.what {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.name {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px var(--pn-space-3);
}

.name b {
  font-weight: 600;
}

.where {
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
}

.detail {
  max-width: 64ch;
  color: var(--pn-text-muted);
}

.is-failed .detail {
  color: var(--pn-text);
}

.raw {
  margin-top: var(--pn-space-1);
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
}

.raw summary {
  width: fit-content;
  cursor: pointer;
}

.raw pre {
  margin: var(--pn-space-1) 0 0;
  white-space: pre-wrap;
  word-break: break-word;
}

.state {
  flex: none;
  width: 190px;
  margin-top: 1px;
}

.lat {
  flex: none;
  width: 64px;
  white-space: nowrap;
  margin-top: 2px;
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
  text-align: right;
}

@container shell-main (max-width: 640px) {
  .check {
    flex-wrap: wrap;
  }

  .state {
    width: auto;
    margin-left: calc(var(--pn-sign) + var(--pn-space-4));
  }

  .lat {
    width: auto;
  }
}
</style>
