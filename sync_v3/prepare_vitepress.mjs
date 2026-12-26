#!/usr/bin/env node
/**
 * VitePress 防崩溃 Markdown 预处理、脱敏硬门禁 & 自动侧边栏生成脚本。
 *
 * 特性：
 * 1. 仅在转义后文本与原文件不一致时写盘，严格保护文件 mtime 以命中 VitePress 增量编译缓存。
 * 2. 跳过 YAML frontmatter、围栏代码块（``` / ~~~）、行内代码（`...`）及 LaTeX 数学公式（$$...$$ / $...$）。
 * 3. 转义非白名单裸尖括号（如 <1000、List<String>、<username>）及正文中的 Vue Mustache {{ }}。
 * 4. 优先根据公开版 docs/.yuque_toc.json 生成侧边栏；当 sync_rules.json 指定 created_desc 时按创建时间逆序排列。
 * 5. 执行硬脱敏断言：扫描公开 docs 目录下的 Markdown 是否命中 scrub_keywords 或残留 yuque.com 链接，命中即非零退出中止构建！
 */

import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(__dirname, '..')
const DOCS_DIR = path.join(REPO_ROOT, 'site', 'docs')
const VITEPRESS_DIR = path.join(DOCS_DIR, '.vitepress')
const SIDEBAR_PATH = path.join(VITEPRESS_DIR, 'sidebar.json')
const SITE_META_PATH = path.join(VITEPRESS_DIR, 'site_meta.json')
const TOC_PATH = path.join(DOCS_DIR, '.yuque_toc.json')
const RULES_PATH = path.join(REPO_ROOT, 'sync_rules.json')

const BOOK_PRIORITY = [
  'LLM',
  'AI Infra',
  'Agent System',
  'RAG对话系统',
  '21 天算法挑战',
  '文本匹配&Embedding',
  '技术积累'
]

const BOOK_DESCRIPTIONS = {
  'LLM': '从 Transformer、预训练、后训练（SFT/RLHF/RLVR/蒸馏）到大模型架构演进与技术报告拆解。',
  'AI Infra': '硬件架构与性能分析、算子开发、分布式训练、推理引擎（vLLM/SGLang）与 KV Cache 优化。',
  'Agent System': 'Harness 拆解、Coding Agent、MCP/CLI/Skill 范式、Sandbox 与多智能体工程实践。',
  'RAG对话系统': '现代 RAG 工程技术栈、检索重排、智能客服工业界调研与 Dialogue System 架构。',
  '21 天算法挑战': '数据结构基础、LeetCode Hot100 刷题记录、高频算法模板与动态规划专题训练。',
  '文本匹配&Embedding': '距离度量、向量数据库（FAISS/Milvus/Annoy）、Reranker 精排与模型部署。',
  '技术积累': '高效开发工具链与工程环境配置实践记录。'
}

const SAFE_HTML_TAGS = new Set([
  'a', 'abbr', 'b', 'blockquote', 'br', 'caption', 'code', 'col', 'colgroup',
  'dd', 'del', 'details', 'div', 'dl', 'dt', 'em', 'figcaption', 'figure',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'img', 'ins', 'kbd', 'li',
  'mark', 'ol', 'p', 'pre', 'q', 'samp', 'small', 'span', 'strong', 'sub',
  'summary', 'sup', 'table', 'tbody', 'td', 'tfoot', 'th', 'thead', 'tr', 'u',
  'ul', 'var', 'wbr', 'video', 'source', 'audio', 'iframe'
])

const IGNORED_DIRS = new Set(['.vitepress', 'node_modules', 'img', 'assets', '.sync_runtime'])

function loadGithubRules() {
  if (!fs.existsSync(RULES_PATH)) return {}
  try {
    const parsed = JSON.parse(fs.readFileSync(RULES_PATH, 'utf8'))
    return parsed.github || {}
  } catch (err) {
    console.warn(`[prepare_vitepress] 读取 sync_rules.json 失败: ${err.message}`)
    return {}
  }
}

function escapeAngleBracketsAndMustache(segment) {
  const commentParts = segment.split(/(<!--[\s\S]*?-->)/g)
  for (let i = 0; i < commentParts.length; i++) {
    const part = commentParts[i]
    if (part.startsWith('<!--') && part.endsWith('-->')) continue

    let out = part
      .replace(/\\?\{\\?\{/g, '&#123;&#123;')
      .replace(/\\?\}\\?\}/g, '&#125;&#125;')
      .replace(/\{\{/g, '&#123;&#123;')
      .replace(/\}\}/g, '&#125;&#125;')

    out = out.replace(/<(\/?)([A-Za-z][A-Za-z0-9-]*)([^<>]*?)(\/?)>/g, (full, slash, tag, attrs, selfClose) => {
      const lower = tag.toLowerCase()
      if (SAFE_HTML_TAGS.has(lower)) {
        return full
      }
      if (!slash && (lower === 'http' || lower === 'https' || lower === 'mailto') && attrs.startsWith(':')) {
        return full
      }
      if (!slash && /^@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(attrs.trim()) && !selfClose) {
        return full
      }
      return `&lt;${slash}${tag}${attrs}${selfClose}&gt;`
    })

    out = out.replace(/<(?=\s|\d|=|!|[_\u4e00-\u9fa5])/g, '&lt;')
    commentParts[i] = out
  }
  return commentParts.join('')
}

function safeLatexBraces(tex) {
  // 防止 LaTeX 中的 {{ }} 被 Vue 误判为插值表达式，并避免 </ 触发 markdown-it-mathjax3 的 HandlerList 异常
  let out = tex
  while (out.includes('{{') || out.includes('}}')) {
    out = out.replace(/\{\{/g, '{ {').replace(/\}\}/g, '} }')
  }
  out = out.replace(/<\//g, '\\lt /')
  return out
}

function processInlineCodeAndMath(line) {
  let result = ''
  let i = 0
  let buf = ''
  const n = line.length

  while (i < n) {
    // 跳过行内代码 `...`
    if (line[i] === '`') {
      if (buf) {
        result += escapeAngleBracketsAndMustache(buf)
        buf = ''
      }
      let tickEnd = i
      while (tickEnd < n && line[tickEnd] === '`') tickEnd++
      const ticks = line.slice(i, tickEnd)
      const closeIdx = line.indexOf(ticks, tickEnd)
      if (closeIdx !== -1) {
        result += line.slice(i, closeIdx + ticks.length)
        i = closeIdx + ticks.length
        continue
      }
      result += ticks
      i = tickEnd
      continue
    }

    // 处理单行块公式 $$...$$ 与行内公式 $...$（去内侧空格以便 mathjax3 识别 + 防 Vue {{ }} 冲突）
    if (line[i] === '$' && (i === 0 || line[i - 1] !== '\\')) {
      const isDouble = (i + 1 < n && line[i + 1] === '$')
      const delim = isDouble ? '$$' : '$'
      const startSearch = i + delim.length
      let closeIdx = line.indexOf(delim, startSearch)
      while (closeIdx !== -1 && line[closeIdx - 1] === '\\') {
        closeIdx = line.indexOf(delim, closeIdx + delim.length)
      }
      if (closeIdx !== -1) {
        const innerRaw = line.slice(startSearch, closeIdx)
        const innerTrim = innerRaw.trim()
        if (innerTrim.length > 0) {
          if (buf) {
            result += escapeAngleBracketsAndMustache(buf)
            buf = ''
          }
          const safeInner = safeLatexBraces(isDouble ? innerRaw : innerTrim)
          result += `${delim}${safeInner}${delim}`
          i = closeIdx + delim.length
          continue
        }
      }
    }

    buf += line[i]
    i++
  }

  if (buf) {
    result += escapeAngleBracketsAndMustache(buf)
  }
  return result
}

function sanitizeMarkdown(content) {
  const eol = content.includes('\r\n') ? '\r\n' : '\n'
  const lines = content.split(/\r?\n/)
  const out = []

  let i = 0
  if (lines.length > 0 && lines[0].trim() === '---') {
    out.push(lines[0])
    i = 1
    while (i < lines.length) {
      const fmLine = lines[i]
      // 净化旧博客 frontmatter 中的不间断空格（\u00a0），防止 VitePress YAML 解析失败
      out.push(fmLine.replace(/\u00a0/g, ' '))
      if (fmLine.trim() === '---' || fmLine.trim() === '...') {
        i++
        break
      }
      i++
    }
  }

  let inFence = false
  let fenceChar = ''
  let fenceLen = 0
  let inDisplayMath = false

  for (; i < lines.length; i++) {
    const line = lines[i]

    if (!inDisplayMath) {
      const fenceMatch = line.match(/^\s{0,3}(`{3,}|~{3,})/)
      if (fenceMatch) {
        const marker = fenceMatch[1]
        if (!inFence) {
          inFence = true
          fenceChar = marker[0]
          fenceLen = marker.length
        } else if (marker[0] === fenceChar && marker.length >= fenceLen && /^\s*$/.test(line.slice(fenceMatch[0].length))) {
          inFence = false
          fenceChar = ''
          fenceLen = 0
        }
        out.push(line)
        continue
      }
    }

    if (inFence) {
      out.push(line)
      continue
    }

    const trimmed = line.trim()
    if (inDisplayMath) {
      out.push(safeLatexBraces(line))
      if (trimmed.includes('$$')) {
        inDisplayMath = false
      }
      continue
    }
    if (trimmed === '$$') {
      inDisplayMath = true
      out.push(line)
      continue
    }
    if (trimmed.startsWith('$$') && trimmed.slice(2).indexOf('$$') === -1) {
      inDisplayMath = true
      out.push(safeLatexBraces(line))
      continue
    }

    out.push(processInlineCodeAndMath(line))
  }

  return out.join(eol)
}

function stripCodeForLinkScan(content) {
  const lines = content.split(/\r?\n/)
  const out = []
  let inFence = false
  let fenceChar = ''
  let fenceLen = 0
  for (const line of lines) {
    const fm = line.match(/^\s{0,3}(`{3,}|~{3,})/)
    if (fm) {
      const marker = fm[1]
      if (!inFence) {
        inFence = true
        fenceChar = marker[0]
        fenceLen = marker.length
      } else if (marker[0] === fenceChar && marker.length >= fenceLen && /^\s*$/.test(line.slice(fm[0].length))) {
        inFence = false
      }
      continue
    }
    if (!inFence) {
      out.push(line.replace(/`[^`\n]+`/g, ''))
    }
  }
  return out.join('\n')
}

function assertPublicClean(mdFiles, ghRules) {
  const scrubKeywords = Array.isArray(ghRules.scrub_keywords) ? ghRules.scrub_keywords.filter(Boolean) : []
  const blockYuque = Boolean(ghRules.block_yuque_links)
  if (scrubKeywords.length === 0 && !blockYuque) return

  const violations = []
  for (const filePath of mdFiles) {
    const rel = path.relative(REPO_ROOT, filePath).split(path.sep).join('/')
    const content = fs.readFileSync(filePath, 'utf8')
    for (const kw of scrubKeywords) {
      if (content.includes(kw)) {
        violations.push(`${rel}: 命中脱敏禁用词「${kw}」`)
      }
    }
    if (blockYuque && stripCodeForLinkScan(content).toLowerCase().includes('yuque.com')) {
      violations.push(`${rel}: 残留语雀链接 (yuque.com)`)
    }
  }
  if (violations.length > 0) {
    console.error('[prepare_vitepress] 脱敏硬门禁未通过，已中止构建：')
    for (const v of violations.slice(0, 20)) {
      console.error(`  - ${v}`)
    }
    process.exit(1)
  }
}

function walkMarkdownFiles(dir, result = []) {
  if (!fs.existsSync(dir)) return result
  const entries = fs.readdirSync(dir, { withFileTypes: true })
  for (const ent of entries) {
    if (ent.name.startsWith('.')) continue
    if (ent.isDirectory()) {
      if (IGNORED_DIRS.has(ent.name)) continue
      walkMarkdownFiles(path.join(dir, ent.name), result)
    } else if (ent.isFile() && ent.name.endsWith('.md')) {
      const fullPath = path.join(dir, ent.name)
      const relFromDocs = path.relative(DOCS_DIR, fullPath).split(path.sep).join('/')
      const parts = relFromDocs.split('/')
      if (relFromDocs === 'index.md' || relFromDocs === 'recent.md') continue
      if (parts.length === 2 && parts[1] === 'index.md') continue
      result.push(fullPath)
    }
  }
  return result
}

function toVitePressLink(relFromRepo) {
  const withoutDocs = relFromRepo.replace(/^docs\//, '').replace(/\.md$/i, '')
  const encoded = withoutDocs
    .split('/')
    .map((seg) => encodeURI(seg))
    .join('/')
  return `/${encoded}`
}

function encodeBookIndexLink(folderPrefix) {
  const clean = folderPrefix.replace(/^\/+|\/+$/g, '')
  if (!clean) return '/'
  return '/' + clean.split('/').map((seg) => encodeURI(seg)).join('/') + '/'
}

function escapeMdInline(text) {
  return String(text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\{\{/g, '{ {')
    .replace(/\}\}/g, '} }')
    .replace(/\[/g, '\\[')
    .replace(/\]/g, '\\]')
}

function estimateReadingMinutes(content) {
  const stripped = String(content || '')
    .replace(/^---\s*\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)/, '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`[^`\n]+`/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/https?:\/\/\S+/g, ' ')
  const cjk = (stripped.match(/[\u4e00-\u9fff]/g) || []).length
  const words = (stripped.replace(/[\u4e00-\u9fff]/g, ' ').match(/[A-Za-z0-9_]+/g) || []).length
  return Math.max(1, Math.round(cjk / 350 + words / 200))
}

function writeIfChanged(filePath, content) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true })
  if (fs.existsSync(filePath) && fs.readFileSync(filePath, 'utf8') === content) {
    return false
  }
  fs.writeFileSync(filePath, content, 'utf8')
  return true
}

function findFirstDocLink(nodes) {
  for (const n of nodes || []) {
    if (n.link && !n.link.endsWith('/')) return n.link
    const nested = findFirstDocLink(n.items)
    if (nested) return nested
  }
  return ''
}

function countTreeDocs(nodes) {
  let c = 0
  for (const n of nodes || []) {
    if (n.link && !n.link.endsWith('/')) c++
    c += countTreeDocs(n.items)
  }
  return c
}

function renderBookIndexMd(bookInfo, treeNodes, docMetaByLink) {
  const lines = []
  lines.push('---')
  lines.push(`title: ${JSON.stringify(bookInfo.title)}`)
  lines.push('outline: [2, 3]')
  lines.push('---')
  lines.push('')
  lines.push(`# ${escapeMdInline(bookInfo.title)}`)
  lines.push('')
  if (bookInfo.description) {
    lines.push(`> ${bookInfo.description}`)
    lines.push('')
  }
  lines.push(`共 **${bookInfo.count}** 篇笔记${bookInfo.latestDate ? ` · 最近更新于 **${bookInfo.latestDate}**` : ''}`)
  if (bookInfo.firstDocLink) {
    lines.push('')
    lines.push(`[从第一篇开始阅读 →](${bookInfo.firstDocLink})`)
  }
  lines.push('')
  lines.push('## 目录大纲')
  lines.push('')

  function renderNodes(nodes, depth) {
    const indent = '  '.repeat(depth)
    for (const n of nodes || []) {
      const safeTitle = escapeMdInline(n.text)
      if (n.link && !n.link.endsWith('/')) {
        const meta = docMetaByLink.get(n.link)
        const suffix = meta && meta.date ? ` <span class="book-toc-date">${meta.date}</span>` : ''
        lines.push(`${indent}- [${safeTitle}](${n.link})${suffix}`)
      } else {
        lines.push(`${indent}- **${safeTitle}**`)
      }
      if (n.items && n.items.length > 0) {
        renderNodes(n.items, depth + 1)
      }
    }
  }

  renderNodes(treeNodes, 0)
  lines.push('')
  return lines.join('\n')
}

function buildMultiSidebarFromToc(tocData) {
  const entries = (tocData.entries || []).slice()
  entries.sort((a, b) => {
    const oa = a.toc_order ?? a.order ?? 0
    const ob = b.toc_order ?? b.order ?? 0
    if (oa !== ob) return oa - ob
    return String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN', { numeric: true })
  })

  const entryKeySet = new Set(entries.map((e) => e.key))
  const childrenMap = new Map()
  const coveredRelPaths = new Set()

  for (const e of entries) {
    const rawParent = e.parent_key || ''
    const p = rawParent && entryKeySet.has(rawParent) ? rawParent : ''
    if (!childrenMap.has(p)) childrenMap.set(p, [])
    childrenMap.get(p).push(e)
  }

  function buildNode(entry, treeDepth) {
    const kids = (childrenMap.get(entry.key) || [])
      .map((child) => buildNode(child, treeDepth + 1))
      .filter(Boolean)

    if (entry.node_kind === 'doc') {
      const relUnderDocs = entry.rel_path.replace(/^docs\//, '')
      const fullPath = path.join(DOCS_DIR, relUnderDocs)
      if (!fs.existsSync(fullPath)) {
        if (kids.length === 0) return null
        return { text: entry.title, collapsed: treeDepth >= 2, items: kids }
      }
      coveredRelPaths.add(entry.rel_path)
      const item = {
        text: entry.title,
        link: toVitePressLink(entry.rel_path)
      }
      if (kids.length > 0) {
        item.collapsed = treeDepth >= 2
        item.items = kids
      }
      return item
    }

    if (kids.length === 0) return null
    return {
      text: entry.title,
      collapsed: treeDepth >= 2,
      items: kids
    }
  }

  const rootEntries = childrenMap.get('') || []
  const multiSidebar = {}
  const books = []

  // Sort books by BOOK_PRIORITY first, then alphabetically
  const sortedRoots = rootEntries.slice().sort((a, b) => {
    const ia = BOOK_PRIORITY.indexOf(a.title)
    const ib = BOOK_PRIORITY.indexOf(b.title)
    if (ia !== -1 && ib !== -1) return ia - ib
    if (ia !== -1) return -1
    if (ib !== -1) return 1
    return String(a.title || '').localeCompare(String(b.title || ''), 'zh-CN', { numeric: true })
  })

  for (const root of sortedRoots) {
    const built = buildNode(root, 0)
    if (!built) continue
    const items = root.node_kind === 'folder' ? (built.items || []) : [built]
    if (items.length === 0) continue

    let folderPrefix = root.folder_rel_path || root.title
    const firstDoc = entries.find(
      (e) => e.node_kind === 'doc' && e.book_name === root.title && e.rel_path
    )
    if (firstDoc) {
      folderPrefix = firstDoc.rel_path.replace(/^docs\//, '').split('/')[0]
    }
    const indexLink = encodeBookIndexLink(folderPrefix)
    const firstDocLink = findFirstDocLink(items)
    const sidebarKey = `/${folderPrefix}/`

    multiSidebar[sidebarKey] = [
      {
        text: root.title,
        items: [
          { text: '📖 专题总览', link: indexLink },
          ...items
        ]
      }
    ]

    books.push({
      title: root.title,
      folderPrefix,
      link: indexLink,
      firstDocLink,
      description: BOOK_DESCRIPTIONS[root.title] || `${root.title}专题知识整理与笔记归档。`,
      count: countTreeDocs(items),
      treeNodes: items
    })
  }

  return { multiSidebar, books, coveredRelPaths, entries }
}

function buildSidebarFromFs(dir, relPrefix = '') {
  if (!fs.existsSync(dir)) return []
  const items = []
  const entries = fs.readdirSync(dir, { withFileTypes: true })
    .filter((ent) => !ent.name.startsWith('.') && !(ent.isDirectory() && IGNORED_DIRS.has(ent.name)))
    .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true }))

  for (const ent of entries) {
    const full = path.join(dir, ent.name)
    const rel = relPrefix ? `${relPrefix}/${ent.name}` : ent.name
    if (ent.isDirectory()) {
      const kids = buildSidebarFromFs(full, rel)
      if (kids.length > 0) {
        items.push({
          text: ent.name,
          collapsed: relPrefix !== '',
          items: kids
        })
      }
    } else if (ent.isFile() && ent.name.endsWith('.md') && rel !== 'index.md') {
      items.push({
        text: ent.name.replace(/\.md$/i, ''),
        link: toVitePressLink(`docs/${rel}`)
      })
    }
  }
  return items
}

function main() {
  if (!fs.existsSync(DOCS_DIR)) {
    console.error(`[prepare_vitepress] 未找到目录: ${DOCS_DIR}`)
    process.exit(1)
  }

  const ghRules = loadGithubRules()
  const mdFiles = walkMarkdownFiles(DOCS_DIR)

  // 1. 脱敏硬门禁前置拦截
  assertPublicClean(mdFiles, ghRules)

  // 2. 按需转义 Markdown（保护 mtime 与数学公式）并统计阅读时长
  let updatedCount = 0
  const readingMinutesByRel = new Map()
  for (const filePath of mdFiles) {
    const original = fs.readFileSync(filePath, 'utf8')
    const sanitized = sanitizeMarkdown(original)
    if (sanitized !== original) {
      fs.writeFileSync(filePath, sanitized, 'utf8')
      updatedCount++
    }
    const relFromDocs = path.relative(DOCS_DIR, filePath).split(path.sep).join('/')
    readingMinutesByRel.set(relFromDocs, estimateReadingMinutes(sanitized))
  }

  // 3. 生成 Multi-Sidebar、专题总览页与 site_meta.json
  let sidebarObj = {}
  let booksMeta = []
  const recentDocs = []
  const docMeta = {}
  const docMetaByLink = new Map()
  let indexUpdated = 0

  if (fs.existsSync(TOC_PATH)) {
    try {
      const tocData = JSON.parse(fs.readFileSync(TOC_PATH, 'utf8'))
      const built = buildMultiSidebarFromToc(tocData)
      sidebarObj = built.multiSidebar
      const bookLinkMap = new Map(built.books.map((b) => [b.title, b.link]))

      for (const e of built.entries) {
        if (e.node_kind !== 'doc' || !e.rel_path) continue
        const relFromDocs = e.rel_path.replace(/^docs\//, '')
        const fullPath = path.join(DOCS_DIR, relFromDocs)
        if (!fs.existsSync(fullPath)) continue
        const date = String(e.yuque_created_at || e.yuque_updated_at || '').slice(0, 10)
        const link = toVitePressLink(e.rel_path)
        const readingMinutes = readingMinutesByRel.get(relFromDocs) || 1
        const bookLink = bookLinkMap.get(e.book_name) || '/'
        const meta = {
          book: e.book_name || '',
          bookLink,
          date,
          readingMinutes
        }
        docMeta[relFromDocs] = meta
        docMetaByLink.set(link, meta)
        recentDocs.push({
          title: e.title,
          link,
          book: e.book_name || '',
          bookLink,
          date,
          readingMinutes
        })
      }

      recentDocs.sort((a, b) => {
        if (a.date && b.date && a.date !== b.date) return b.date.localeCompare(a.date)
        if (a.date && !b.date) return -1
        if (!a.date && b.date) return 1
        return a.title.localeCompare(b.title, 'zh-CN', { numeric: true })
      })

      for (const b of built.books) {
        const bookDocs = recentDocs.filter((d) => d.book === b.title)
        const latestDate = bookDocs.find((d) => d.date)?.date || ''
        const sampleDocs = bookDocs.slice(0, 3).map((d) => ({ title: d.title, link: d.link }))
        const info = {
          title: b.title,
          folderPrefix: b.folderPrefix,
          link: b.link,
          firstDocLink: b.firstDocLink,
          description: b.description,
          count: b.count,
          latestDate,
          sampleDocs
        }
        booksMeta.push(info)

        const idxPath = path.join(DOCS_DIR, b.folderPrefix, 'index.md')
        const idxContent = renderBookIndexMd(info, b.treeNodes, docMetaByLink)
        if (writeIfChanged(idxPath, idxContent)) {
          indexUpdated++
        }
      }
    } catch (err) {
      console.warn(`[prepare_vitepress] 解析 .yuque_toc.json 失败，回退目录扫描: ${err.message}`)
      sidebarObj = { '/': buildSidebarFromFs(DOCS_DIR) }
    }
  } else {
    sidebarObj = { '/': buildSidebarFromFs(DOCS_DIR) }
  }

  // 4. 按需写入 sidebar.json 与 site_meta.json（保护 mtime）
  fs.mkdirSync(VITEPRESS_DIR, { recursive: true })
  const sidebarUpdated = writeIfChanged(SIDEBAR_PATH, JSON.stringify(sidebarObj, null, 2) + '\n')
  const siteMeta = {
    totalDocs: recentDocs.length || mdFiles.length,
    bookCount: booksMeta.length,
    books: booksMeta,
    recentDocs,
    docMeta
  }
  const metaUpdated = writeIfChanged(SITE_META_PATH, JSON.stringify(siteMeta, null, 2) + '\n')

  console.log(
    `[prepare_vitepress] 扫描 ${mdFiles.length} 篇公开 Markdown（脱敏门禁通过），按需覆写 ${updatedCount} 篇，` +
    `专题总览更新 ${indexUpdated} 个，多侧边栏${sidebarUpdated ? '已更新' : '未变化'}，元数据${metaUpdated ? '已更新' : '未变化'}。`
  )
}

main()
