# yuque-sync — 语雀一源多端增量同步工具

把**语雀**作为唯一写作源，**一条命令**自动完成：

- **飞书 Wiki（私有全量镜像）**：支持父子节点无损迁移、公式与图片自动清洗、只读对账护栏。
- **GitHub Pages 个人主页（公开脱敏静态站）**：本地 VitePress 编译输出纯静态 HTML（学习路径首页、专题隔离侧边栏、时间线归档、全文搜索、公式与图片放大预览）。**博客仓库零脚本、零 Actions、零 Secrets**。

---

## 新手 3 步上手（3 分钟跑通）

无需手写 JSON、无需自己生成密钥、无需手查飞书 `space_id` 或建「已归档」节点：

```bash
# 1. 克隆仓库
git clone https://github.com/ningshixian/yuque-sync
cd yuque-sync

# 2. 启动交互式配置向导（自动检测/安装依赖、自动发现语雀库与飞书空间、生成配置与全局别名）
./yuque-sync setup

# 3. 以后每次写完语雀，终端敲这一句即可
sync-yuque
```

> **支持按需单端使用**：在 `setup` 向导中可选择 **双端（飞书 + 博客）** / **仅 GitHub 博客**（最轻量，无需建飞书应用、无需装 Pandoc）/ **仅飞书 Wiki**（无需装 Node.js）。

---

## 日常命令速查

| 命令 | 说明 |
| :--- | :--- |
| `sync-yuque`（或 `./yuque-sync`） | 一键增量同步（无变更约 1–2 秒秒退；首次无配置自动进入向导） |
| `sync-yuque doctor` | **一键体检排错**（环境 / 凭证 / 语雀 / 飞书空间 / 博客仓 / 加密状态，红灯给修复命令） |
| `sync-yuque cookie` | **10 秒换语雀 Cookie**（隐藏输入，先联网测通再写回 `.env.local`） |
| `sync-yuque setup` | 重新运行配置向导（新增知识库、切换单双端、补绑新飞书空间；安全保留既有密钥） |
| `sync-yuque --pages-only` | 只更新并推送纯静态 GitHub 博客 |
| `sync-yuque --feishu-only` | 只增量同步飞书 Wiki |
| `sync-yuque --force-pages` | 语雀无变更时，也强制重导重建并推送博客（改主题/规则后常用） |
| `sync-yuque --no-push` | 只构建并镜像到本地博客目录，不执行 `git push` |
| `sync-yuque guard verify` | 飞书只读对账与公式/污染巡检（`repair` / `cleanup` 默认干跑，`--yes` 才真执行） |

---

## 准备事项（按你选的模式看）

- **语雀 `_yuque_session` Cookie**（必需，免费版可用）：浏览器登录 `yuque.com` → `F12` → `Application` → `Cookies` → 复制 `_yuque_session` 的值。向导里隐藏粘贴即可，**过期时跑 `sync-yuque cookie`**。
- **飞书自建应用**（仅启用飞书时需要）：在[飞书开放平台](https://open.feishu.cn)建应用、启用机器人、开通 `drive:drive`、`drive:file:upload`、`docs:permission.member:create`、`docs:document:import`、`docx:document`、`docx:document:write_only`、`wiki:wiki`、`wiki:node:create` 并发布版本，然后把应用加为**每个目标飞书 Wiki 空间的管理员**。其余 `space_id` 发现与「已归档」节点创建全部由 `setup` 向导自动完成。
- **GitHub 博客仓**（仅启用博客时需要）：准备一个空仓库（如 `<你的用户名>.github.io`），向导中直接贴本地路径或 GitHub 克隆地址即可。

---

## 技术架构

```mermaid
flowchart LR
    Y["语雀知识库 (TOC / Docs API)"] --> G["sync_v3/toc_gate.py\n元数据门控 + HTTP/2 直拉"]
    G -->|"0 变更 (~1.3s 秒退)"| E["退出"]
    G -->|"有变更"| S["sync_state.enc\nFernet 加密快照 + WAL"]
    G -->|"私有原文"| R[".sync_runtime/yuque_raw/\n(gitignored)"]

    R -->|"通道 A: 飞书私有口径"| F["sync_v3/sync_feishu.py\n四级异步流水线 + 无损迁移"]
    F --> FG["sync_v3/feishu_guard.py\n对账 / 修复 / 清理"]
    F --> FW["飞书 Wiki"]

    R -->|"通道 B: 公开脱敏口径"| SR["sync_v3/sync_rules.py\n过滤 + 8 类敏感扫描 + 脱敏门禁"]
    SR --> PV["sync_v3/prepare_vitepress.mjs\n转义 / Multi-Sidebar / 专题目录页"]
    PV --> VP["VitePress Build\n(site/ 自定义主题)"]
    VP --> PP["sync_v3/publish_pages.py\n四重校验 + pack.useSparse=false"]
    PP --> GH["纯静态 GitHub Pages 仓库"]
```

### 目录结构

```text
yuque-sync/
├── yuque-sync                 # 统一入口（setup / doctor / cookie / guard / 一键同步）
├── scripts/sync_yuque.sh      # 增量同步编排脚本
├── sync_v3/
│   ├── onboarding.py          # 新手向导、一键体检与 Cookie 更新
│   ├── toc_gate.py            # 元数据门控 + HTTP/2 并发直拉 + 死链熔断
│   ├── content_preprocess.py  # 公式/KaTeX 修复、WebP/TIF 转 PNG、占位标签清理
│   ├── state_store.py         # Fernet 加密 sync_state.enc + 本地 WAL 断点续传
│   ├── feishu_auth.py         # tenant_access_token（推荐）与 user OAuth 兼容
│   ├── sync_rules.py          # 双口径过滤、8 类敏感扫描、--reexport、脱敏门禁
│   ├── sync_feishu.py         # 飞书四级异步流水线、Pandoc 跳过、父子无损迁移
│   ├── feishu_guard.py        # 飞书只读对账 verify / 修复 repair / 清理 cleanup
│   ├── prepare_vitepress.mjs  # 防崩转义、Multi-Sidebar、专题总览与 site_meta
│   └── publish_pages.py       # 四重安全防线 + 纯净镜像推送博客仓
├── site/                      # 本地 VitePress 站点构建器与自定义阅读主题
├── y2f/                       # 兼容 CLI（暴露 setup/doctor/cookie/sync/guard 及经典阶段）
├── docs/legacy-y2f.md         # 经典 y2f / wandao 全量迁移说明（归档）
└── tests/                     # 零联网 Mock 单元测试
```

---

## 安全红线

- **凭证与隐私永不入库**：`.env.local`（`chmod 600`）、`sync_rules.json`、`sync_state.enc`、`.sync_runtime/` 全部 `.gitignore`；博客仓只收编译后的纯静态 HTML/资源，并自动保留其 `README.md` 与 `CNAME`。
- **双门禁脱敏拦截**：公开导出前执行 8 类敏感正则扫描；构建前与推送前双重扫描 `scrub_keywords` 与 `yuque.com` 残留，命中立即中止推送。
- **飞书绝不物理删除**：父节点更新时确认全部子节点迁移成功后才归档旧节点；`guard repair/cleanup` 默认干跑，排除正式库 ID 全集且带数量熔断保护。

---

## FAQ

**Q：语雀需要付费会员 Token 吗？**  
不需要，使用浏览器 `_yuque_session` Cookie 拉取；过期后跑 `sync-yuque cookie` 即可 10 秒换新。

**Q：出错了怎么快速定位？**  
运行 `sync-yuque doctor`，会逐项检测依赖、配置、语雀 Cookie、飞书授权、空间绑定、加密状态和博客仓，并直接给出修复命令。

**Q：老版本 `y2f` / `wandao` 命令还能用吗？**  
完整保留，相关说明已归档至 [docs/legacy-y2f.md](docs/legacy-y2f.md)。

## 测试

```bash
python3 -m py_compile sync_v3/*.py y2f/*.py
bash -n yuque-sync scripts/sync_yuque.sh
python3 -m unittest tests/test_all.py tests/test_upgrade.py tests/test_oneclick.py tests/test_onboarding.py < /dev/null
```

## License

MIT，见 [LICENSE](LICENSE)。
