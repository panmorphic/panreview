<script setup lang="ts">
// Settings (/settings/:section): the machines you drive, configured. A sticky
// list of sections on the left says how each one stands; the section on the
// right opens with what it controls for you, then its ruled groups. Under
// 900px of sheet the list becomes one line that scrolls sideways.
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useSettingsStore } from '../stores/settings'
import { useSystemStore } from '../stores/system'
import { useThemeStore } from '../stores/theme'
import PEmpty from '../ui/PEmpty.vue'
import PPage from '../ui/PPage.vue'
import PSkeleton from '../ui/PSkeleton.vue'
import AppearancePanel from './AppearancePanel.vue'
import ConnectionsPanel from './ConnectionsPanel.vue'
import DocumentsPanel from './DocumentsPanel.vue'
import LineupPanel from './LineupPanel.vue'
import ReadinessSection from './ReadinessSection.vue'
import SettingsHead from './SettingsHead.vue'
import StoragePanel from './StoragePanel.vue'
import { SECTIONS, sectionPath, type SettingsSectionId } from './sections'

export type { SettingsSectionId } from './sections'

type Tone = 'ok' | 'warn' | 'bad' | 'muted'

const VALID = new Set<string>(SECTIONS.map((s) => s.id))

const settings = useSettingsStore()
const system = useSystemStore()
const theme = useThemeStore()
const route = useRoute()

const section = computed<SettingsSectionId>(() => {
  const param = typeof route.params.section === 'string' ? route.params.section : ''
  return VALID.has(param) ? (param as SettingsSectionId) : 'readiness'
})

// On a narrow sheet the list scrolls sideways; the current section is brought into view.
// In the next frame, with the page's own layout: asked mid-mount, it lays the page out
// before the settings are even sent for.
const nav = ref<HTMLElement | null>(null)
watch(
  section,
  () => {
    requestAnimationFrame(() => nav.value?.querySelector('[aria-current="page"]')?.scrollIntoView?.({ inline: 'center', block: 'nearest' }))
  },
  { immediate: true, flush: 'post' },
)

const ready = computed(() => settings.status === 'ready' && system.status === 'ready')
const failure = computed(() => settings.error ?? system.error)

// One short line of state under each section's name, so the list doubles as a summary.
const hints = computed<Record<SettingsSectionId, { text: string; tone: Tone }>>(() => {
  const read = system.status === 'ready'
  const { lineup, trouble } = system
  const n = system.ready.length
  // A list not read yet, or not readable, claims nothing: "None" would be a guess.
  const unread = { text: failure.value ? 'Unread' : 'Reading', tone: 'muted' } as const
  return {
    readiness: !read
      ? unread
      : !lineup
        ? { text: 'No model chosen', tone: 'warn' }
        : trouble
          ? { text: trouble.title, tone: 'bad' }
          : { text: 'Every seat has its model', tone: 'ok' },
    models: !read ? unread : lineup ? { text: `${lineup.name} · ${lineup.roles.length} seats`, tone: 'muted' } : { text: 'None chosen', tone: 'warn' },
    connections: !read ? unread : n ? { text: `${n} ready`, tone: 'muted' } : { text: 'None ready', tone: 'warn' },
    documents: !settings.values ? unread : { text: settings.values.literature.enabled ? 'Related work on' : 'Related work off', tone: 'muted' },
    appearance: {
      text: `${theme.choice === 'system' ? 'System' : theme.choice === 'dark' ? 'Dark' : 'Light'} · ${theme.density === 'compact' ? 'Dense' : 'Roomy'}${theme.size === 'default' ? '' : theme.size === 'large' ? ' · Large' : ' · Small'}`,
      tone: 'muted',
    },
    storage: { text: 'This machine', tone: 'muted' },
  }
})

function reload(): void {
  void settings.load()
  void system.load()
}

onMounted(() => {
  if (settings.status === 'idle') void settings.load()
  void system.load()
})
</script>

<template>
  <PPage title="Settings" class="settings">
    <template #meta><span>Kept in your data folder on this machine. Keys stay with the server.</span></template>

    <div class="frame">
      <nav ref="nav" class="nav" aria-label="Settings sections">
        <ol>
          <li v-for="s in SECTIONS" :key="s.id">
            <RouterLink :to="sectionPath(s.id)" class="item" :aria-current="section === s.id ? 'page' : undefined">
              <span class="label">{{ s.label }}</span>
              <span :class="['hint', `tone-${hints[s.id].tone}`]"><span class="dot" aria-hidden="true" />{{ hints[s.id].text }}</span>
            </RouterLink>
          </li>
        </ol>
      </nav>

      <!-- Each panel is its own labelled section; the error and loading states carry the heading. -->
      <div class="body">
        <AppearancePanel v-if="section === 'appearance'" />
        <template v-else-if="settings.status === 'error' || system.status === 'error'">
          <SettingsHead :section="section" />
          <PEmpty title="Could not read the settings" tone="bad" :retry="reload">
            {{ failure?.detail ?? failure?.message }}
          </PEmpty>
        </template>
        <template v-else-if="!ready && !system.health">
          <SettingsHead :section="section" />
          <PSkeleton :lines="8" />
        </template>
        <ReadinessSection v-else-if="section === 'readiness'" />
        <LineupPanel v-else-if="section === 'models'" />
        <ConnectionsPanel v-else-if="section === 'connections'" />
        <DocumentsPanel v-else-if="section === 'documents'" />
        <StoragePanel v-else-if="section === 'storage'" />
      </div>
    </div>
  </PPage>
</template>

<style scoped>
/* The head, the list and the section share one measure. */
.settings {
  --pn-page-max: calc(1150px + 2 * var(--pn-page-pad));
}

.frame {
  display: grid;
  grid-template-columns: 216px minmax(0, 1fr);
  gap: var(--pn-space-7);
  align-items: start;
}

.nav {
  position: sticky;
  top: calc(var(--pn-above, 0px) + var(--pn-space-5));
}

.nav ol {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  list-style: none;
  border-left: 1px solid var(--pn-border);
}

.item {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin-left: -1px;
  padding: var(--pn-space-2) var(--pn-space-4);
  border-left: 2px solid transparent;
  color: var(--pn-text-muted);
  text-decoration: none;
  transition:
    color var(--pn-dur-1) var(--pn-ease),
    border-color var(--pn-dur-1) var(--pn-ease);
}

.item:hover {
  color: var(--pn-text);
  text-decoration: none;
}

.item[aria-current='page'] {
  border-left-color: var(--pn-ink);
  color: var(--pn-text);
}

.label {
  font-size: var(--pn-text-sm);
  font-weight: 500;
}

.item[aria-current='page'] .label {
  font-weight: 600;
}

.hint {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--pn-border-strong);
}

.tone-ok .dot {
  background: var(--pn-ok);
}

.tone-warn .dot {
  background: var(--pn-warn);
}

.tone-bad .dot {
  background: var(--pn-danger);
}

.tone-bad {
  color: var(--pn-danger);
}

.body {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-7);
  min-width: 0;
  max-width: 880px;
}

.body :deep(.set-panel) {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-7);
  min-width: 0;
}

.body :deep(.pn-mono),
.body :deep(code) {
  font-size: var(--pn-text-xs);
}

/* Narrow: the list becomes one line of sections that scrolls sideways. */
@container shell-main (max-width: 900px) {
  .frame {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--pn-space-5);
  }

  .nav {
    position: static;
    margin-inline: calc(-1 * var(--pn-page-pad));
    padding-inline: var(--pn-page-pad);
    overflow-x: auto;
    scrollbar-width: none;
    border-bottom: 1px solid var(--pn-border);
    /* Sections cut at the edge fade into the margin, which says the line
       scrolls; the fade is the page padding wide, so nothing at rest dims.
       The second layer keeps the rule underneath whole. */
    mask:
      linear-gradient(to right, transparent, #000 var(--pn-page-pad), #000 calc(100% - var(--pn-page-pad)), transparent),
      linear-gradient(#000 0 0) bottom / 100% 1px no-repeat;
  }

  .nav ol {
    flex-direction: row;
    gap: var(--pn-space-5);
    border-left: 0;
  }

  .item {
    margin: 0;
    padding: var(--pn-space-2) 0;
    border-left: 0;
    border-bottom: 2px solid transparent;
    white-space: nowrap;
  }

  .item[aria-current='page'] {
    border-bottom-color: var(--pn-ink);
  }

  .hint {
    display: none;
  }
}
</style>
