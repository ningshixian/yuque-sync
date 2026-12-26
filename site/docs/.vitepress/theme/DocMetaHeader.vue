<script setup>
import { computed } from 'vue'
import { useData } from 'vitepress'
import siteMeta from '../site_meta.json'

const { page, frontmatter } = useData()

const meta = computed(() => {
  if (frontmatter.value?.layout === 'home') return null
  const rel = String(page.value?.relativePath || '')
  if (!rel || rel === 'index.md' || rel === 'recent.md') return null
  if (rel.split('/').length === 2 && rel.endsWith('/index.md')) return null
  return siteMeta?.docMeta?.[rel] || null
})
</script>

<template>
  <div v-if="meta" class="nsx-doc-meta">
    <nav class="nsx-breadcrumb" aria-label="面包屑">
      <a href="/">首页</a>
      <span class="nsx-sep">/</span>
      <a :href="meta.bookLink">{{ meta.book }}</a>
    </nav>
    <div class="nsx-meta-badges">
      <span v-if="meta.date" class="nsx-meta-item">发布于 {{ meta.date }}</span>
      <span v-if="meta.readingMinutes" class="nsx-meta-item">约 {{ meta.readingMinutes }} 分钟阅读</span>
    </div>
  </div>
</template>
