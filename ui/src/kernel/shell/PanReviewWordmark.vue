<template>
  <span class="pn-wordmark"><span class="pan">Pan</span><span class="review">Review</span></span>
</template>

<style scoped>
/* The panel's part in lead, the review you make of it in ink. */
.pn-wordmark {
  font-family: var(--pn-font-display);
  font-size: var(--pn-wordmark-size, 19px);
  font-optical-sizing: auto;
  line-height: 1;
  letter-spacing: -0.025em;
  white-space: nowrap;
}

.pan {
  font-weight: 450;
  color: var(--pn-graphite);
}

.review {
  font-weight: 650;
  color: var(--pn-ink);
}
</style>
