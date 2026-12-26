<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vitepress'

const progress = ref(0)
const zoomSrc = ref('')
const zoomAlt = ref('')
const route = useRoute()

const progressStyle = computed(() => ({
  transform: `scaleX(${progress.value})`
}))

function updateProgress() {
  const doc = document.documentElement
  const scrollTop = window.scrollY || doc.scrollTop || 0
  const maxScroll = Math.max(0, doc.scrollHeight - doc.clientHeight)
  progress.value = maxScroll > 0 ? Math.min(1, Math.max(0, scrollTop / maxScroll)) : 0
}

function closeZoom() {
  zoomSrc.value = ''
  zoomAlt.value = ''
}

function onDocClick(ev) {
  const target = ev.target
  if (!(target instanceof HTMLImageElement)) return
  if (!target.closest('.vp-doc')) return
  ev.preventDefault()
  zoomSrc.value = target.currentSrc || target.src
  zoomAlt.value = target.alt || ''
}

function onKeyDown(ev) {
  if (ev.key === 'Escape' && zoomSrc.value) {
    closeZoom()
  }
}

watch(
  () => route.path,
  () => {
    closeZoom()
    requestAnimationFrame(updateProgress)
  }
)

onMounted(() => {
  updateProgress()
  window.addEventListener('scroll', updateProgress, { passive: true })
  window.addEventListener('resize', updateProgress, { passive: true })
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  window.removeEventListener('scroll', updateProgress)
  window.removeEventListener('resize', updateProgress)
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="nsx-progress-track" aria-hidden="true">
    <div class="nsx-progress-bar" :style="progressStyle" />
  </div>
  <Teleport to="body">
    <div
      v-if="zoomSrc"
      class="nsx-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label="图片预览"
      @click="closeZoom"
    >
      <img :src="zoomSrc" :alt="zoomAlt" class="nsx-lightbox-img" @click.stop="closeZoom" />
      <p v-if="zoomAlt" class="nsx-lightbox-caption">{{ zoomAlt }}</p>
      <button type="button" class="nsx-lightbox-close" aria-label="关闭预览" @click.stop="closeZoom">×</button>
    </div>
  </Teleport>
</template>
