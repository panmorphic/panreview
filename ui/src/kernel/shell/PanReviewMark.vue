<script setup lang="ts">
// The PanReview mark: a P whose stem is the panel's draft, hatched in graphite, and
// whose bowl is yours, in ink.
import { useId } from 'vue'

const hatch = `pn-mark-hatch-${useId()}`
</script>

<template>
  <svg class="panreview-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <defs>
      <pattern :id="hatch" width="2.6" height="2.6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect class="draft" width="1.15" height="2.6" />
      </pattern>
    </defs>
    <rect x="6" y="5" width="6" height="22" :fill="`url(#${hatch})`" />
    <path class="ink" d="M12 5H18.5A8 8 0 0 1 18.5 21H12V15.5H18.5A2.5 2.5 0 0 0 18.5 10.5H12Z" />
  </svg>
</template>

<style scoped>
.panreview-mark {
  display: inline-block;
  flex: none;
  width: var(--pn-mark-size, 28px);
  height: var(--pn-mark-size, 28px);
}

.draft {
  fill: var(--pn-graphite);
}

.ink {
  fill: var(--pn-ink);
}
</style>
