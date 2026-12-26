import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitepress'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const sidebarPath = path.join(__dirname, 'sidebar.json')
const siteMetaPath = path.join(__dirname, 'site_meta.json')

let sidebar = {}
if (fs.existsSync(sidebarPath)) {
  try {
    sidebar = JSON.parse(fs.readFileSync(sidebarPath, 'utf8'))
  } catch (err) {
    console.warn('[vitepress] 读取 sidebar.json 失败，使用空侧边栏:', err.message)
  }
}

let siteMeta = { books: [] }
if (fs.existsSync(siteMetaPath)) {
  try {
    siteMeta = JSON.parse(fs.readFileSync(siteMetaPath, 'utf8'))
  } catch (err) {
    console.warn('[vitepress] 读取 site_meta.json 失败，使用空元数据:', err.message)
  }
}

function escapeRegExp(str) {
  return String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function buildNav(books) {
  const nav = [
    { text: '首页', link: '/' },
    { text: '最近更新', link: '/recent', activeMatch: '^/recent' }
  ]
  const list = Array.isArray(books) ? books : []
  const primary = list.slice(0, 4)
  const overflow = list.slice(4)

  for (const b of primary) {
    const rawPrefix = `/${b.folderPrefix}/`
    const encodedPrefix = b.link
    nav.push({
      text: b.title,
      link: b.link,
      activeMatch: `^(${escapeRegExp(rawPrefix)}|${escapeRegExp(encodedPrefix)})`
    })
  }

  if (overflow.length > 0) {
    nav.push({
      text: '更多专题',
      items: overflow.map((b) => ({
        text: `${b.title} (${b.count})`,
        link: b.link
      }))
    })
  }

  return nav
}

export default defineConfig({
  lang: 'zh-CN',
  title: 'Ningshixian Notes',
  description: 'AI、LLM、RAG、Agent、AI Infra 与算法工程个人知识库',
  ignoreDeadLinks: true,
  lastUpdated: false,
  markdown: {
    math: true,
    attrs: {
      disable: true
    }
  },

  // 避免隐藏文件或临时状态进入构建
  srcExclude: ['**/.*'],

  themeConfig: {
    siteTitle: 'Ningshixian Notes',
    nav: buildNav(siteMeta.books),
    sidebar,
    search: {
      provider: 'local',
      options: {
        translations: {
          button: {
            buttonText: '搜索文档',
            buttonAriaLabel: '搜索文档'
          },
          modal: {
            noResultsText: '未找到相关内容',
            resetButtonTitle: '清除搜索条件',
            footer: {
              selectText: '选择',
              navigateText: '切换',
              closeText: '关闭'
            }
          }
        }
      }
    },
    outline: {
      level: [2, 3],
      label: '本页目录'
    },
    docFooter: {
      prev: '上一篇',
      next: '下一篇'
    },
    returnToTopLabel: '返回顶部',
    sidebarMenuLabel: '专题目录',
    darkModeSwitchLabel: '外观',
    socialLinks: [
      { icon: 'github', link: 'https://github.com/ningshixian/ningshixian.github.io' }
    ]
  }
})
