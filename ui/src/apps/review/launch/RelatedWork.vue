<script setup lang="ts">
// Whether the panel also reads related work found outside this machine. The terms are
// shown and changed here first, because they are all that leaves.
import { computed, onMounted, ref, watch } from 'vue'
import { ApiError } from '../../../kernel/api/problem'
import { useSettingsStore } from '../../../kernel/stores/settings'
import PButton from '../../../kernel/ui/PButton.vue'
import { useReviewStore } from '../store'

const props = defineProps<{ sourceIds: string[] }>()
/** One term a line; empty searches nothing. */
const terms = defineModel<string>({ required: true })
const settings = useSettingsStore()
const review = useReviewStore()
const service = ref<string | null>(null)
const busy = ref(false)
const failure = ref<string | null>(null)
const on = computed(() => settings.values?.literature.enabled === true)

watch(() => props.sourceIds.join(), () => {
  terms.value = ''
  service.value = null
  failure.value = null
})

async function suggest(): Promise<void> {
  busy.value = true
  failure.value = null
  try {
    const found = await review.searchTerms(props.sourceIds)
    service.value = found.service
    terms.value = found.terms.join('\n')
  } catch (cause) {
    if (!(cause instanceof ApiError)) throw cause
    failure.value = cause.detail ?? cause.message
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (settings.status === 'idle') void settings.load()
})
</script>

<template>
  <section class="related" aria-labelledby="launch-related">
    <h3 id="launch-related" class="pn-label">Related work</h3>
    <p v-if="!on" class="pn-faint">
      The panel reads only what you add. To let it also cite related work found outside, turn on
      <RouterLink to="/settings/documents">Look up related work</RouterLink>.
    </p>
    <p v-else-if="!sourceIds.length" class="pn-faint">Add the submission first; then you can choose what to search for.</p>
    <template v-else>
      <p class="pn-faint">
        One search term a line, five at most. Only these words are sent{{ service ? ` to ${service}` : '' }}; leave the box empty to search nothing.
      </p>
      <textarea v-model="terms" class="pn-input" rows="4" aria-label="Search terms, one a line" placeholder="burst buffer placement" />
      <p><PButton size="sm" icon="search" :loading="busy" @click="suggest">Suggest terms</PButton></p>
      <p v-if="failure" class="bad" role="alert">{{ failure }}</p>
    </template>
  </section>
</template>

<style scoped>
.related {
  display: flex;
  flex-direction: column;
  gap: var(--pn-space-2);
  font-size: var(--pn-text-sm);
}

.related p {
  margin: 0;
}

.bad {
  color: var(--pn-danger);
}
</style>
