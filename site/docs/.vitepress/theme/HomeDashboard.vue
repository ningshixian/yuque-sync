<script setup>
import { computed } from 'vue'
import siteMeta from '../site_meta.json'

const books = computed(() => siteMeta?.books || [])
const totalDocs = computed(() => siteMeta?.totalDocs || 0)
const recentTop = computed(() => (siteMeta?.recentDocs || []).slice(0, 10))

const bookByTitle = computed(() => {
  const m = new Map()
  for (const b of books.value) {
    m.set(b.title, b)
  }
  return m
})

const learningPath = computed(() => {
  const defs = [
    {
      step: '01',
      title: '算法与数据结构筑基',
      desc: 'LeetCode Hot100、双指针/滑窗/二分/回溯/动态规划高频模板。',
      book: '21 天算法挑战'
    },
    {
      step: '02',
      title: '大模型核心原理与训练',
      desc: 'Transformer 架构演进、手撕模型、SFT/RLHF/RLVR 与后训练链路。',
      book: 'LLM'
    },
    {
      step: '03',
      title: '检索增强与智能体系统',
      desc: '现代 RAG、向量数据库与重排、Harness 拆解、Coding Agent 工程实践。',
      book: 'Agent System',
      extraBook: 'RAG对话系统'
    },
    {
      step: '04',
      title: 'AI Infra 性能与工程',
      desc: 'GPU 架构、算子优化、分布式训练、vLLM/SGLang 与推理加速。',
      book: 'AI Infra'
    }
  ]
  return defs
    .map((d) => {
      const b = bookByTitle.value.get(d.book)
      const extra = d.extraBook ? bookByTitle.value.get(d.extraBook) : null
      if (!b) return null
      return {
        ...d,
        link: b.link,
        count: b.count,
        extraLink: extra ? extra.link : '',
        extraTitle: extra ? extra.title : ''
      }
    })
    .filter(Boolean)
})
</script>

<template>
  <div class="nsx-home">
    <section class="nsx-stats-strip" aria-label="知识库概览">
      <div class="nsx-stat">
        <span class="nsx-stat-num">{{ books.length }}</span>
        <span class="nsx-stat-label">大体系专题</span>
      </div>
      <div class="nsx-stat">
        <span class="nsx-stat-num">{{ totalDocs }}</span>
        <span class="nsx-stat-label">篇精选笔记</span>
      </div>
      <div class="nsx-stat">
        <span class="nsx-stat-num">{{ recentTop[0]?.date || '持续更新' }}</span>
        <span class="nsx-stat-label">最近同步日期</span>
      </div>
      <a href="/recent" class="nsx-stat nsx-stat-link">
        <span class="nsx-stat-num">时间线 →</span>
        <span class="nsx-stat-label">按年份浏览全部</span>
      </a>
    </section>

    <section id="learning-path" class="nsx-section">
      <div class="nsx-section-head">
        <h2>推荐学习路径</h2>
        <p>按从基础到工程的顺序组织，点击即可进入对应专题目录</p>
      </div>
      <div class="nsx-path-grid">
        <div v-for="stage in learningPath" :key="stage.step" class="nsx-path-card">
          <span class="nsx-path-step">STEP {{ stage.step }}</span>
          <h3>
            <a :href="stage.link">{{ stage.title }}</a>
          </h3>
          <p>{{ stage.desc }}</p>
          <div class="nsx-path-links">
            <a :href="stage.link" class="nsx-pill">{{ stage.book }} · {{ stage.count }}</a>
            <a v-if="stage.extraLink" :href="stage.extraLink" class="nsx-pill nsx-pill-soft">
              {{ stage.extraTitle }}
            </a>
          </div>
        </div>
      </div>
    </section>

    <section id="topics" class="nsx-section">
      <div class="nsx-section-head">
        <h2>全部专题知识库</h2>
        <p>每个专题拥有独立侧边栏与教材式章节目录，翻页仅在当前专题内推进</p>
      </div>
      <div class="nsx-book-grid">
        <article v-for="book in books" :key="book.title" class="nsx-book-card">
          <div class="nsx-book-top">
            <h3>
              <a :href="book.link">{{ book.title }}</a>
            </h3>
            <span class="nsx-count-badge">{{ book.count }} 篇</span>
          </div>
          <p class="nsx-book-desc">{{ book.description }}</p>
          <ul v-if="book.sampleDocs && book.sampleDocs.length" class="nsx-book-samples">
            <li v-for="doc in book.sampleDocs" :key="doc.link">
              <a :href="doc.link">{{ doc.title }}</a>
            </li>
          </ul>
          <div class="nsx-book-footer">
            <span v-if="book.latestDate" class="nsx-muted">更新于 {{ book.latestDate }}</span>
            <a :href="book.link" class="nsx-enter-link">进入专题 →</a>
          </div>
        </article>
      </div>
    </section>

    <section id="recent" class="nsx-section">
      <div class="nsx-section-head nsx-section-head-row">
        <div>
          <h2>最近更新</h2>
          <p>快速浏览近期新增与沉淀的技术笔记</p>
        </div>
        <a href="/recent" class="nsx-enter-link">查看全部 {{ totalDocs }} 篇 →</a>
      </div>
      <div class="nsx-recent-list">
        <div v-for="doc in recentTop" :key="doc.link" class="nsx-recent-row">
          <span class="nsx-recent-date">{{ doc.date || '—' }}</span>
          <a :href="doc.link" class="nsx-recent-title">{{ doc.title }}</a>
          <div class="nsx-recent-meta">
            <a :href="doc.bookLink" class="nsx-topic-tag">{{ doc.book }}</a>
            <span class="nsx-read-min">{{ doc.readingMinutes }} 分钟</span>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
