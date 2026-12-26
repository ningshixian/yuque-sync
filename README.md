# yuque-sync — 语雀多端增量同步工具

以**语雀**为唯一数据源，按两套独立口径一键增量同步到两个目标端：

- **个人飞书 Wiki（私有全量镜像）**：支持父子节点无损迁移、纯文本跳过 Pandoc、公式与图片自动清洗、加密断点续传与只读对账护栏。
- **GitHub Pages 个人主页（公开脱敏静态站）**：本地通过 VitePress 编译生成纯静态 HTML（带学习路径首页、Multi-Sidebar 专题隔离、教材式目录页、时间线归档、本地全文搜索、MathJax 公式、阅读进度条与图片放大预览），**博客仓库只收纯静态产物，零脚本、零 Actions、零 Secrets**。

---

## 技术架构（v3 极速增量同步引擎）

### 端到端数据流

```mermaid
flowchart LR
    Y["语雀知识库 (TOC / Docs API)"] --> G["sync_v3/toc_gate.py\n元数据门控 + HTTP/2 并发直拉"]
    G -->|"0 变更 (~1.3s 秒退)"| E["退出"]
    G -->|"有变更"| S["sync_state.enc\nFernet 加密快照 + WAL"]
    G -->|"私有原文"| R[".sync_runtime/yuque_raw/\n(gitignored)"]

    R -->|"通道 A: 飞书私有口径"| F["sync_v3/sync_feishu.py\n四级异步流水线 + AIMD 限流"]
    F --> FG["sync_v3/feishu_guard.py\n对账 / 公式修复 / 副产品清理"]
    F --> FW["飞书 Wiki 空间\n(无损迁移子节点 + 已归档)"]

    R -->|"通道 B: GitHub 公开脱敏口径"| SR["sync_v3/sync_rules.py\n规则过滤 + 8 类敏感扫描 + 脱敏门禁"]
    SR --> D["site/docs/\n(gitignored 导出区)"]
    D --> PV["sync_v3/prepare_vitepress.mjs\n转义 / Multi-Sidebar / 专题目录页 / site_meta"]
    PV --> VP["VitePress Build\n(含自定义主题与 MathJax)"]
    VP --> PP["sync_v3/publish_pages.py\n四重安全校验 + pack.useSparse=false 推送"]
    PP --> GH["纯静态 GitHub Pages 仓库\n(HTML / CSS / JS / 图片 + .nojekyll)"]
```

### 目录结构

```text
yuque-sync/
├── scripts/
│   └── sync_yuque.sh          # 一键增量同步入口脚本（支持 alias sync-yuque）
├── sync_v3/                   # v3 极速增量同步核心引擎
│   ├── toc_gate.py            # TOC 元数据门控、HTTP/2 并发直拉、死链熔断、--resume
│   ├── content_preprocess.py  # 公式双反斜杠/KaTeX 修复、WebP/TIF 转 PNG、占位标签清理
│   ├── state_store.py         # Fernet 加密 sync_state.enc + 本地 WAL 断点续传
│   ├── feishu_auth.py         # 飞书 tenant_access_token（推荐）与 user OAuth 兼容
│   ├── sync_rules.py          # 双口径过滤、8 类敏感扫描、--reexport、脱敏硬门禁
│   ├── sync_feishu.py         # 飞书异步四级流水线、Pandoc 跳过、父子无损迁移
│   ├── feishu_guard.py        # 飞书只读对账 verify / 修复 repair / 清理 cleanup
│   ├── prepare_vitepress.mjs  # Markdown 防崩转义、Multi-Sidebar、专题总览与 site_meta
│   └── publish_pages.py       # 四重安全防线 + 纯净镜像推送纯静态博客仓
├── site/                      # 本地 VitePress 站点构建器（与博客仓彻底解耦）
│   ├── package.json
│   └── docs/
│       ├── index.md           # 学习者首页（嵌入 HomeDashboard 组件）
│       ├── recent.md          # 最近更新与年份时间线归档页
│       └── .vitepress/
│           ├── config.mjs     # 顶栏动态导航、Multi-Sidebar、本地中文搜索、MathJax
│           └── theme/         # 自定义 Vue 主题（进度条、Lightbox、面包屑、仪表盘）
├── y2f/                       # 经典全量迁移 CLI（兼容保留，同时暴露 sync / guard 入口）
├── tests/                     # 零联网 Mock 单元测试（45+ 用例）
├── .env.local.example         # 环境变量凭证模板
├── sync_rules.example.json    # 双口径与脱敏规则模板
├── requirements.txt           # v3 Python 依赖
│
│  # 以下个人配置与运行态均已 .gitignore，绝不会提交入库：
├── .env.local                 # 本地凭证（chmod 600）
├── sync_rules.json            # 个人飞书空间映射与 GitHub 过滤/脱敏词表
├── sync_state.enc             # Fernet 加密的增量状态与全量 TOC 快照
├── .sync_runtime/             # 私有原文、toc_full.json、敏感命中清单、WAL 与 manifests
├── site/node_modules/         # 本地 Node 依赖
└── site/docs/<各公开专题>/     # 动态导出的公开子集与自动生成的专题 index.md
```

### 核心模块职责速查

| 模块 | 关键设计 |
| :--- | :--- |
| `sync_v3/toc_gate.py` | 巡检语雀 TOC 元数据，0 变更约 1.3s 退出码 `10` 秒退；少量变更走 HTTP/2 直拉，`latexcode=true` 原生 LaTeX；外链图床 8s 超时 + 死链主机熔断（避免卡死）。 |
| `sync_v3/sync_rules.py` | 区分 `feishu`（私有镜像）与 `github`（公开子集）；内置手机号/邮箱/身份证/求职备考/代理 VPN/内网链接/疑似凭据/住址 8 类扫描；祖先回溯修复孤儿文档；任一公开 md/HTML 命中 `scrub_keywords` 或残留 `yuque.com` 直接中止构建。 |
| `sync_v3/state_store.py` | 全量状态与标题/路径元数据使用 `FEISHU_TOKEN_KEY` 进行 Fernet 加密存储（`sync_state.enc`），配合本地 `.sync_runtime/sync_state.wal.jsonl` 断点续传。 |
| `sync_v3/sync_feishu.py` | 纯文本直传跳过 Pandoc，含图文档走 Pandoc 打包 `.docx`；AIMD 自适应并发限流；带子节点的父文档更新时，验证全部子节点迁移至新节点后才将旧父节点移入「已归档」，**绝不物理删除**。 |
| `sync_v3/prepare_vitepress.mjs` | 保护未变更文件 `mtime` 命中构建缓存；恢复语雀原生 `toc_order`；输出 Multi-Sidebar 对象（每个专题独立侧边栏 + 二级折叠 + 顶部「专题总览」）、各专题 `index.md` 与 `site_meta.json`（含预计阅读时长）。 |
| `sync_v3/publish_pages.py` | 推送前执行 4 项硬校验（目标仓合法且不同于工具仓、HTML 数 >= 10、禁代码/敏感文件、脱敏硬门禁）；镜像时保留目标仓 `.git`、`README.md`、`CNAME`；推送时强制 `-c pack.useSparse=false`，避免跨目录资源重构时重发旧 blob。 |

---

## 快速使用指南（v3 增量同步模式）

### 环境要求

- Python `3.11+`
- Node.js `20+`
- `pandoc`（仅含图文档导入飞书时需要，macOS 可用 `brew install pandoc`）
- Git（已配置目标博客仓推送权限）

### 第 1 步：克隆与安装依赖

```bash
git clone https://github.com/ningshixian/yuque-sync
cd yuque-sync

pip3 install -r requirements.txt
(cd site && npm install)
```

### 第 2 步：准备凭证文件 `.env.local`

```bash
cp .env.local.example .env.local
chmod 600 .env.local
```

生成一个 Fernet 加密密钥（用于加密保存 `sync_state.enc`）：

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

在 `.env.local` 中填写：

- `YUQUE_BOOK_URL="auto"`（自动发现你的语雀知识库，并按 `sync_rules.json` 过滤）
- `YUQUE_TOKEN`：浏览器登录语雀 → F12 → Application → Cookies → `_yuque_session` 的值
- `FEISHU_AUTH_MODE="tenant"`（推荐：把飞书自建应用/机器人加为各目标 Wiki 空间管理员，免扫码永不过期）
- `FEISHU_APP_ID` / `FEISHU_APP_SECRET`
- `FEISHU_TOKEN_KEY`：上面生成的 Fernet 密钥
- `GITHUB_PAGES_REPO_DIR`：本地纯静态博客仓库路径（例如 `../ningshixian.github.io`）

### 第 3 步：配置飞书自建应用权限

在[飞书开放平台](https://open.feishu.cn)创建自建应用并启用机器人能力，开通以下权限并发布版本：

- `drive:drive`、`drive:file:upload`
- `docs:permission.member:create`、`docs:document:import`
- `docx:document`、`docx:document:write_only`
- `wiki:wiki`、`wiki:node:create`

将机器人/应用加为**每个目标飞书 Wiki 空间的管理员**，并可用以下命令验证鉴权连通性：

```bash
set -a && source .env.local && set +a
python3 sync_v3/feishu_auth.py --status
```

### 第 4 步：配置双口径规则 `sync_rules.json`

```bash
cp sync_rules.example.json sync_rules.json
```

按你的实际知识库编辑：

- `feishu.exclude_books`：排除不想同步到飞书的库；
- `feishu.book_targets`：每个知识库对应的飞书 `space_id`、`parent_node_token`、`archive_node_token`（用于旧父节点归档）；
- `github.include_books` / `book_only_year` / `book_only_titles` / `exclude_titles` / `exclude_title_contains`：控制公开博客收录范围；
- `github.scrub_keywords` / `block_yuque_links`：公开构建脱敏硬门禁词表。

### 第 5 步：配置一键别名并日常使用

推荐在 `~/.zshrc` 中添加别名：

```bash
echo 'alias sync-yuque="/你的绝对路径/yuque-sync/scripts/sync_yuque.sh"' >> ~/.zshrc
source ~/.zshrc
```

常用命令速查：

```bash
# 推荐：一键增量同步语雀 -> 飞书 + 本地构建脱敏推送纯静态博客
sync-yuque

# 等价 CLI 入口（无需旧 config.json）
python3 -m y2f sync

# 按需控制
sync-yuque --feishu-only     # 仅增量同步飞书
sync-yuque --pages-only      # 仅导出公开子集并构建/推送纯静态博客
sync-yuque --force-pages     # 语雀无变更时，也强制重导重建并推送博客（改样式/规则时常用）
sync-yuque --no-push         # 仅构建并镜像到本地博客目录，不执行 git commit/push

# 飞书对账 / 修复 / 清理（默认只读干跑，--yes 才真执行）
python3 -m y2f guard verify
python3 -m y2f guard repair          # 干跑出清单；--one 验证单块；--yes 全量修复
python3 -m y2f guard cleanup         # 干跑出清单；--yes 移入回收站

# 仅重导公开 Markdown 子集（基于本地 .sync_runtime/toc_full.json）
python3 sync_v3/sync_rules.py --reexport
```

---

## 安全红线与工程护栏

- **公开仓绝无代码与隐私**：`.env.local`、`sync_rules.json`、`sync_state.enc`、`.sync_runtime/` 全部 `.gitignore`；博客仓只收编译后的纯静态 HTML/CSS/JS/图片。
- **双门禁脱敏拦截**：导出前执行 8 类敏感正则扫描；VitePress 构建前与推送前双重扫描 `scrub_keywords` 与 `yuque.com` 残留，命中立即非零退出中止推送。
- **飞书知识库不破坏**：绝不物理删除旧节点；父节点更新时确认全部子节点迁移成功后才归档旧节点；`feishu_guard.py` 默认干跑，正式库文档 ID 全集永远排除，且带数量熔断保护。
- **大资源仓库推送优化**：`publish_pages.py` 推送时禁用 Git `pack.useSparse`（`-c pack.useSparse=false`），避免 VitePress 将图片打包至 `assets/` 时跨目录重传大量既有 blob。

---

## 兼容模式：经典全量迁移流水线（`y2f`）

仓库同时完整保留了初版 `y2f`（零第三方依赖、Python 3.10+ 标准库）的 8 阶段全量迁移能力，适合首次整库冷迁移或离线回备份：

```mermaid
flowchart LR
    I["inventory 盘点/日期/死链"] --> B
    A["preflight 环境检查"] --> B["export (yuque-dl / wandao)"]
    B --> C["preprocess 规则与公式预处理"]
    C --> D["import 导入飞书 Wiki"]
    D --> E["verify 逐库对账扫描"]
    E --> F["repair 公式修复+污染清理 (默认干跑)"]
    F --> G["cleanup 云盘副产品清理 (默认干跑)"]
    G --> H["backup 回导出本地 Obsidian"]
    B --> P["publish-github 轻量静态站 (默认干跑)"]
```

常用命令：

```bash
python3 -m y2f all                          # 交互向导生成 config.json 并跑 8 阶段全流程
python3 -m y2f --book <slug> all            # 单库试迁
python3 -m y2f gui                          # 本地可视化界面（仅绑 127.0.0.1）
python3 -m y2f inventory                    # 语雀盘点（库/篇数/日期/死链）
python3 -m y2f preflight                    # 环境/权限体检
python3 -m y2f backup                       # 飞书回导出本地 Markdown
python3 -m y2f repair --one                 # 先修一块公式人工验渲染
python3 -m y2f repair --yes                 # 确认后全修
python3 -m y2f cleanup --yes                # 清云盘副产品（进回收站）
python3 -m y2f verify                       # 最终对账
```

> 使用 `wandao` 后端时仅使用源码并应用 `patches/wandao-blockquote-formula.patch`（说明见 [patches/README.md](patches/README.md)），切勿打开 wandao 插件中心；推荐优先使用 v3 增量同步或 `yuque-dl` 后端。

---

## 保真度与常见踩坑

| 场景 | 表现与对策 |
| :--- | :--- |
| 正文/标题/列表/代码块/图片 | 基本完整；图片默认本地化防盗链，WebP/TIF 自动转 PNG |
| 行内/块级公式 | 预修双重反斜杠 `\\frac`、`\left\[`、`\color{c}{x}`、内空格与 `{{ }}` 冲突；飞书侧 `repair` 兜底尾随反斜杠与字面 `$...$` 残留 |
| 语雀 CDN 外链图片 | 8s 超时 + 死链主机熔断（避免旧外链拖死全量拉取）；发布页启用防盗链友好本地化或 `no-referrer` |
| 父文档带子节点更新 | v3 `sync_feishu.py` 先迁移全部子节点并校验成功后，才将旧父节点移入「已归档」 |
| macOS Bash 3.2 空数组 | `sync_yuque.sh` 使用 `${PUB_ARGS[@]+"${PUB_ARGS[@]}"}` 兼容 `set -u` |
| 跨目录资源重构 Git Push 慢 | `publish_pages.py` 强制 `-c pack.useSparse=false`，大幅减少重复对象传输 |
| 孤儿公开文档不进侧边栏 | `sync_rules.py` 自动沿原目录树向上回溯至最近保留的祖先，不泄露私密父标题 |
| 语雀 Cookie 过期 | 从浏览器重新复制 `_yuque_session` 更新 `.env.local` 中 `YUQUE_TOKEN` 即可 |

## FAQ

**Q：语雀需要付费会员 Token 吗？**  
不需要。走浏览器 `_yuque_session` Cookie 拉取，凭证仅存本地 `.env.local`（`chmod 600`、`.gitignore`），不写进仓库或日志。

**Q：支持增量同步吗？**  
支持。运行 `sync-yuque`（或 `python3 -m y2f sync`），先走 `toc_gate.py` 元数据门控（0 变更约 1–2 秒秒退），仅对变更文档增量拉取、预处理、同步飞书并更新纯静态博客。

**Q：为什么博客仓库里没有任何源码和 GitHub Actions？**  
为了保持博客仓库 100% 纯粹与安全：所有凭证、加密状态、规则与 VitePress 构建器都留在 `yuque-sync` 本地工具仓，博客仓只放编译后的纯静态 HTML/资源，零 Secrets 暴露风险。

**Q：飞书同步会不会误删我的既有文档？**  
不会。v3 引擎绝不物理删除飞书节点（旧父节点仅归档）；`feishu_guard.py` 的修复/清理默认干跑并排除正式库 ID 全集，需人工确认清单后加 `--yes` 才执行（且删除进回收站）。

## 测试

```bash
python3 -m py_compile sync_v3/*.py y2f/*.py
node --check sync_v3/prepare_vitepress.mjs
node --check site/docs/.vitepress/config.mjs
bash -n scripts/sync_yuque.sh
python3 -m unittest tests/test_all.py tests/test_upgrade.py tests/test_oneclick.py < /dev/null
```

## License

MIT，见 [LICENSE](LICENSE)。本仓库不含 wandao 源码（AGPL-3.0），若使用 classic `wandao` 后端请同时遵守其许可证。
