<script setup lang="ts">
// Settings › Models: the lineup in use, made concrete. First from where its models
// come from (each server or agent, where it runs, how it stands and the seats its models
// fill), then from the seats' side. With no lineup yet, one model for every seat.
import { computed, ref } from 'vue'
import { ApiError } from '../api/problem'
import { useSettingsStore } from '../stores/settings'
import { useSystemStore } from '../stores/system'
import PButton from '../ui/PButton.vue'
import PIcon from '../ui/PIcon.vue'
import PStatus from '../ui/PStatus.vue'
import { groupLineupRoles, lineupSources, roleLabel, seatDiversityNotice, STANDING, WHERE_LABEL } from './adapters'
import ChooseModel from './ChooseModel.vue'
import LineupEditor from './LineupEditor.vue'
import LineupOthers from './LineupOthers.vue'
import LineupSeats from './LineupSeats.vue'
import SettingsGroup from './SettingsGroup.vue'
import SettingsHead from './SettingsHead.vue'

const settings = useSettingsStore()
const system = useSystemStore()
const active = computed(() => system.lineup)
const sources = computed(() => lineupSources(active.value, system.sources))
const seats = computed(() => (active.value ? (groupLineupRoles(active.value.roles).find((g) => g.id === 'seats')?.roles ?? []) : []))
const diversity = computed(() => seatDiversityNotice(seats.value))
const editing = ref(false)
const warnings = computed(() => system.lineups.find((l) => l.active)?.warnings ?? [])
const switching = ref<string | null>(null)
const switchError = ref<string | null>(null)

async function use(name: string): Promise<void> {
  switching.value = name
  switchError.value = null
  try {
    await settings.activateLineup(name)
  } catch (cause) {
    if (!(cause instanceof ApiError)) throw cause
    const errors = Array.isArray(cause.problem.errors) ? `: ${cause.problem.errors.join('; ')}` : ''
    switchError.value = `${cause.detail ?? cause.message}${errors}`
  } finally {
    switching.value = null
  }
}

function seatNames(roles: readonly { role: string }[]): string {
  const names = roles.slice(0, 4).map((r) => roleLabel(r.role))
  return roles.length > 4 ? `${names.join(', ')} and ${roles.length - 4} more` : names.join(', ')
}
</script>

<template>
  <section class="set-panel" aria-labelledby="set-models-h">
    <SettingsHead section="models">
      <template v-if="active" #meta>
        <span>Lineup <span class="pn-mono lineup">{{ active.name }}</span></span>
        <span class="pn-num">{{ active.roles.length }} seats from {{ sources.length }} {{ sources.length === 1 ? 'source' : 'sources' }}</span>
      </template>
    </SettingsHead>

    <SettingsGroup v-if="!active" title="Choose a model" lede="One model can fill every seat. You can give single seats another one afterwards.">
      <ChooseModel />
    </SettingsGroup>
    <template v-else>
      <SettingsGroup title="Where your models come from" :count="sources.length" lede="Each server or agent, where it is, how it stands, and the seats each of its models fills.">
        <ul class="pn-rows nodes">
          <li v-for="n in sources" :key="n.source?.id ?? 'none'" :class="['node', `w-${n.where}`]">
            <div class="n-head">
              <span class="where">
                <PIcon :name="n.where === 'cloud' ? 'cloud' : 'server'" :size="14" />
                {{ WHERE_LABEL[n.where] }}
              </span>
              <b class="name">{{ n.source?.name ?? 'Not in Settings' }}</b>
              <PStatus v-if="n.source" class="ready" :status="STANDING[n.source.state].status" :label="STANDING[n.source.state].label" />
              <PStatus v-else class="ready" status="failed" label="No server or agent has these" />
            </div>
            <ul class="models">
              <li v-for="m in n.models" :key="m.route" class="model">
                <span class="pn-mono m-name">{{ m.name }}</span>
                <span class="used">
                  Fills <b class="pn-num">{{ m.roles.length }}</b> {{ m.roles.length === 1 ? 'seat' : 'seats' }}: {{ seatNames(m.roles) }}
                </span>
              </li>
            </ul>
          </li>
        </ul>
        <p v-if="diversity" class="pn-pencil note">
          <span class="pn-sign pn-sign--pencil" aria-hidden="true" />
          <span>{{ diversity }}</span>
        </p>
      </SettingsGroup>

      <SettingsGroup
        title="Seats"
        :count="active.roles.length"
        :lede="editing ? 'Pick the model for each seat.' : 'Every seat in the lineup, the model in it and where that model runs.'"
      >
        <template v-if="!editing" #actions>
          <PButton icon="edit" @click="editing = true">Change seats</PButton>
        </template>
        <LineupEditor v-if="editing" :lineup="active" @done="editing = false" />
        <LineupSeats v-else :roles="active.roles" />
        <div v-if="!editing && settings.lastSaved" class="saved" role="status">
          <span>
            Saved <span class="pn-mono">{{ settings.lastSaved.name }}</span><template v-if="settings.lastSaved.name === active.name">, in use for new reviews</template>.
            <template v-if="settings.lastSaved.warnings?.length && settings.lastSaved.name !== active.name"> Its order makes a node swap more than it must: {{ settings.lastSaved.warnings.join(' ') }}</template>
          </span>
          <PButton size="sm" variant="ghost" @click="settings.lastSaved = null">Dismiss</PButton>
        </div>
        <div v-if="!editing && warnings.length" class="pn-pencil note">
          <span class="pn-sign pn-sign--pencil" aria-hidden="true" />
          <span>This order makes a node swap more than it must: {{ warnings.join(' ') }}</span>
        </div>
      </SettingsGroup>
    </template>

    <LineupOthers v-if="active" :active="active" :switching="switching" :error="switchError" @use="use" />
  </section>
</template>

<style scoped>
.lineup {
  color: var(--pn-text);
}

.node {
  flex-direction: column;
  align-items: stretch;
  gap: var(--pn-space-2);
  padding: var(--pn-space-4) 0;
}

.n-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-4);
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

.w-cloud .where {
  color: var(--pn-text);
}

.name {
  flex: 1 1 auto;
  max-width: 100%;
  overflow-wrap: break-word;
  font-size: var(--pn-text-sm) !important;
}

.ready {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 100%;
}

.via {
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
}

.models {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-1);
  margin: 0;
  padding: 0 0 0 calc(128px + var(--pn-space-4));
  list-style: none;
}

.model {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px var(--pn-space-4);
}

.m-name {
  color: var(--pn-text);
}

.used {
  flex-basis: 100%;
  color: var(--pn-text-muted);
}

.used b {
  color: var(--pn-text);
  font-weight: 600;
}

.note {
  display: flex;
  align-items: baseline;
  gap: var(--pn-space-3);
  margin-top: var(--pn-space-2);
  padding: var(--pn-space-3) var(--pn-space-4) var(--pn-space-3) calc(var(--pn-edge) + var(--pn-space-4));
  color: var(--pn-text-muted);
  font-size: var(--pn-text-sm);
}

.saved {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--pn-space-2) var(--pn-space-4);
  color: var(--pn-text-muted);
  font-size: var(--pn-text-sm);
}

.err {
  color: var(--pn-danger);
}

@container shell-main (max-width: 640px) {
  .where {
    width: auto;
  }

  .models {
    padding-left: 0;
  }
}
</style>
