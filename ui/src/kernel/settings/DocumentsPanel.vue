<script setup lang="ts">
// Settings › Documents: how a source is read when you add it (text recognition,
// formulas, figures through the lineup's vision seat), and whether a review may look up
// related work outside this machine.
import { computed, ref } from 'vue'
import { ApiError } from '../api/problem'
import { useSettingsStore, type Settings } from '../stores/settings'
import { useToastsStore } from '../stores/toasts'
import SettingsGroup from './SettingsGroup.vue'
import SettingsHead from './SettingsHead.vue'
import VisionPanel from './VisionPanel.vue'

const settings = useSettingsStore()
const toasts = useToastsStore()
const error = ref<string | null>(null)

interface Option {
  title: string
  say: string
  cost: string
  on: boolean
  set: (on: boolean) => Partial<Settings>
}

const reading = computed<Option[]>(() => {
  const now = settings.values!.documents
  return [
    {
      title: 'Recognize text on scanned pages',
      say: 'A scanned PDF has pictures of pages and no text. With this on, the words are read off the pictures so they can be quoted.',
      cost: 'Slower to add scanned files.',
      on: now.ocr,
      set: (ocr) => ({ documents: { ...now, ocr } }),
    },
    {
      title: 'Read formulas as text',
      say: 'Equations become text that can be quoted and checked, instead of an image.',
      cost: 'Adds time to every page.',
      on: now.formulas,
      set: (formulas) => ({ documents: { ...now, formulas } }),
    },
  ]
})
const outside = computed<Option[]>(() => [{
  title: 'Look up related work',
  say: 'Before a review you see a few search terms, change them, and send them. What comes back becomes a source the panel can cite. The document itself is never sent.',
  cost: 'The search terms go to OpenAlex, or to Semantic Scholar and a web search when you set their keys.',
  on: settings.values!.literature.enabled,
  set: (enabled) => ({ literature: { enabled } }),
}])
const groups = computed(() => [
  { title: 'Reading PDFs', lede: 'Docling cuts PDF, Markdown, text and LaTeX into quotable spans, here on this machine.', options: reading.value },
  { title: 'Related work', lede: 'Off until you turn it on, because search terms tell an outside service what an unpublished document is about.', options: outside.value },
])

async function toggle(option: Option, on: boolean): Promise<void> {
  error.value = null
  try {
    await settings.save(option.set(on))
    toasts.push('Saved', 'ok')
  } catch (cause) {
    error.value = cause instanceof ApiError ? (cause.detail ?? cause.message) : String(cause)
  }
}
</script>

<template>
  <section class="set-panel" aria-labelledby="set-documents-h">
    <SettingsHead section="documents">
      <template #meta><span>Applies to sources you add from now on. Sources already read stay as they are.</span></template>
    </SettingsHead>

    <p v-if="error" class="err" role="alert">Not saved: {{ error }}</p>
    <SettingsGroup v-for="g in groups" :key="g.title" :title="g.title" :lede="g.lede">
      <ul class="pn-rows">
        <li v-for="o in g.options" :key="o.title" class="opt">
          <label class="opt-label">
            <span class="col">
              <b>{{ o.title }}</b>
              <span class="say">{{ o.say }}</span>
              <span class="cost">{{ o.cost }}</span>
            </span>
            <span class="state">{{ o.on ? 'On' : 'Off' }}</span>
            <input class="pn-switch" type="checkbox" :checked="o.on" :disabled="settings.saving" @change="toggle(o, ($event.target as HTMLInputElement).checked)" />
          </label>
        </li>
      </ul>
    </SettingsGroup>

    <SettingsGroup title="Describing figures and equations" lede="A vision model describes each figure as the source comes in, so seats can quote and check it.">
      <VisionPanel />
    </SettingsGroup>
  </section>
</template>

<style scoped>
.opt {
  padding: 0;
}

.opt-label {
  flex: 1;
  display: flex;
  align-items: flex-start;
  gap: var(--pn-space-4);
  padding: var(--pn-space-4) 0;
  cursor: pointer;
}

.col {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.col b {
  font-weight: 600;
}

.say {
  max-width: 64ch;
  color: var(--pn-text-muted);
}

.cost {
  color: var(--pn-text-faint);
  font-size: var(--pn-text-xs);
}

.state {
  flex: none;
  margin-top: 1px;
  color: var(--pn-text-muted);
  font-size: var(--pn-text-xs);
}

.err {
  color: var(--pn-danger);
  font-size: var(--pn-text-sm);
}
</style>
