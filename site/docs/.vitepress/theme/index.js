import { h } from 'vue'
import DefaultTheme from 'vitepress/theme'
import HomeDashboard from './HomeDashboard.vue'
import RecentArchive from './RecentArchive.vue'
import DocMetaHeader from './DocMetaHeader.vue'
import ReadingProgress from './ReadingProgress.vue'
import './custom.css'

export default {
  extends: DefaultTheme,
  Layout() {
    return h(DefaultTheme.Layout, null, {
      'layout-top': () => h(ReadingProgress),
      'doc-before': () => h(DocMetaHeader)
    })
  },
  enhanceApp({ app }) {
    app.component('HomeDashboard', HomeDashboard)
    app.component('RecentArchive', RecentArchive)
  }
}
