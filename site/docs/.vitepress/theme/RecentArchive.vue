<script setup>
import { computed, ref } from 'vue'
import siteMeta from '../site_meta.json'

const selectedBook = ref('ALL')
const allDocs = computed(() => siteMeta?.recentDocs || [])
const books = computed(() => siteMeta?.books || [])

const filteredDocs = computed(() => {
  if (selectedBook.value === 'ALL') return allDocs.value
  return allDocs.value.filter((d) => d.book === selectedBook.value)
})

const groupedByYear = computed(() => {
  const groups = []
  const byYear = new Map()
  for (const doc of filteredDocs.value) {
    const year = doc.date ? doc.date.slice(0, 4) : '其他'
    if (!byYear.has(year)) {
      const bucket = { year, docs: [] }
      byYear.set(year, bucket)
      groups.push(bucket)
    }
    byYear.get(year).docs.push(doc)
  }
  return groups
})
</script>

<template>
  <div class="nsx-archive">
    <div class="nsx-archive-filters" role="tablist" aria-label="按专题筛选">
      <button
        type="button"
        class="nsx-filter-pill"
        :class="{ active: selectedBook === 'ALL' }"
        @click="selectedBook = 'ALL'"
      >
        全部 <span>{{ allDocs.length }}</span>
      </button>
      <button
        v-for="b in books"
        :key="b.title"
        type="button"
        class="nsx-filter-pill"
        :class="{ active: selectedBook === b.title }"
        @click="selectedBook = b.title"
      >
        {{ b.title }} <span>{{ b.count }}</span>
      </button>
    </div>

    <div v-for="group in groupedByYear" :key="group.year" class="nsx-year-group">
      <h2 class="nsx-year-title">
        {{ group.year }}
        <span class="nsx-year-count">{{ group.docs.length }} 篇</span>
      </h2>
      <div class="nsx-recent-list">
        <div v-for="doc in group.docs" :key="doc.link" class="nsx-recent-row">
          <span class="nsx-recent-date">{{ doc.date || '—' }}</span>
          <a :href="doc.link" class="nsx-recent-title">{{ doc.title }}</a>
          <div class="nsx-recent-meta">
            <a :href="doc.bookLink" class="nsx-topic-tag">{{ doc.book }}</a>
            <span class="nsx-read-min">{{ doc.readingMinutes }} 分钟</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
