# 语雀 → 飞书 / GitHub 双目标同步流水线

语雀是唯一数据源，两个同步目标、两种口径：

- **个人飞书 Wiki**：私有镜像，整库迁移 + 本地 Markdown 备份（可当 Obsidian vault）
- **GitHub Pages 主页**：公开脱敏子集，全文站内阅读、年份归档、按时间逆序

一条命令跑完整流程，每步可验证，失败断点续跑，删除类操作默认干跑。

实战验证规模：10 个知识库、574 篇文档 → 10 个飞书 Wiki（607 节点），
含公式修复 79 处、污染节点清理 87 个、云盘副产品清理 738 项；
GitHub 侧 5 库 + 按年挑篇共 284 篇全文上站（敏感扫描拦下 8 篇未公开）。

零第三方依赖，Python 3.10+ 标准库。导出有两种后端：
[yuque-dl](https://github.com/gxr404/yuque-dl)（cookie 下载，免 Chrome，推荐新用户）
或 [wandao](https://github.com/tllovesxs/wandao)（源码命令行路线）；
飞书导入仍经 wandao。本仓库负责编排、规则过滤、预处理、对账、修复、
清理、回备份与静态站发布——也就是迁移里真正容易翻车的部分。

## v3 极速增量同步（推荐日常手动同步）

在保留原有 `y2f` 全部阶段能力的基础上，新增 `sync_v3/` 增量同步引擎，**彻底解耦同步工具与博客仓库**：

- **工具仓（本仓库）**：集中存放同步引擎、加密状态 `sync_state.enc`、规则配置 `sync_rules.json` 与本地 VitePress 构建器（`site/`）；所有个人凭证、运行态与私有原文均已 `.gitignore`。
- **博客仓（GitHub Pages）**：仅接收本地编译后的纯静态 HTML/CSS/JS/图片 + `.nojekyll`，零脚本、零 Actions、零 Secrets。

### 1. 安装依赖

```bash
pip3 install -r requirements.txt
(cd site && npm install)
```

### 2. 配置凭证与双口径规则

```bash
cp .env.local.example .env.local          # 填入 YUQUE_TOKEN / FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_TOKEN_KEY / GITHUB_PAGES_REPO_DIR
cp sync_rules.example.json sync_rules.json # 配置飞书目标空间与 GitHub 公开过滤/脱敏规则
```

### 3. 日常手动同步命令

```bash
python3 -m y2f sync                      # 一键增量同步语雀 -> 飞书 + 本地构建脱敏推送纯静态博客
./scripts/sync_yuque.sh --feishu-only    # 仅同步飞书
./scripts/sync_yuque.sh --pages-only     # 仅更新并推送纯静态博客
./scripts/sync_yuque.sh --force-pages    # 语雀无变更时也重导重建并推送博客
./scripts/sync_yuque.sh --no-push        # 仅镜像到本地博客目录，不执行 git commit/push
python3 -m y2f guard verify              # 飞书只读对账与公式/污染巡检
```

## 流程

```mermaid
flowchart LR
    I[inventory<br/>语雀盘点/日期/死链] --> B
    A[preflight<br/>环境/权限检查] --> B[export<br/>yuque-dl 或 wandao]
    B --> C[preprocess<br/>规则过滤+敏感扫描+公式预处理]
    C --> D[import<br/>导入飞书 Wiki]
    D --> E[verify<br/>逐库对账扫描]
    E --> F[repair<br/>公式修复+污染清理]
    F --> G[cleanup<br/>云盘副产品清理]
    G --> H[backup<br/>回导出本地]
    B --> P[publish-github<br/>静态站生成/分批推送]
    F -. 干跑默认 .-> F
    G -. 干跑默认 .-> G
    P -. 默认干跑 .-> P
```

每阶段可单独跑：`python3 -m y2f <阶段>`；全流程：`python3 -m y2f all`。
每阶段写 manifest 到 `state/manifests/`；export/import 按库记断点，
重跑自动跳过已完成的库。

## 快速开始

> **先试迁一个小库**：config 里只配 1 个篇数少的库（或全程加 `--book <slug>`），
> 跑通 export→import→verify、人工抽查公式/图片/代码渲染，再配全部库。
> 导入非幂等，目标 Wiki 必须是新建的空 Wiki。

### 0. 克隆本仓库

```bash
git clone https://github.com/ningshixian/yuque-to-feishu
cd yuque-to-feishu
python3 --version   # 需要 3.10+
```

### 1. 准备 wandao（只用源码，禁止未签名安装包）

在本仓库目录内克隆（默认路径 `./wandao`，已被 .gitignore 排除）：

```bash
git clone https://github.com/tllovesxs/wandao
cd wandao && git apply ../patches/wandao-blockquote-formula.patch && cd ..
```

export 阶段会用隔离 Chrome profile 打开语雀登录页，扫码/登录由你本人完成；
需要本机装有 Chrome 或 Edge。

补丁修引用块公式空白，说明见 [patches/README.md](patches/README.md)。
**永远不要打开 wandao 插件中心**：插件无沙箱，等于任意代码执行。

### 2. 准备飞书自建应用

在[飞书开放平台](https://open.feishu.cn)建自建应用，启用机器人能力，
开通权限：`drive:drive`、`drive:file:upload`、`docs:permission.member:create`、
`docs:document:import`、`docx:document`、`docx:document:write_only`、
`wiki:wiki`、`wiki:node:create`。发布应用后，把应用加为**每个目标 Wiki 的管理员**。
目标 Wiki 先手动建好（空白模板即可），打开首页复制链接，
末段就是 `wiki_root_token`（形如 `https://my.feishu.cn/wiki/<这一段>`）。
应用要发布一个版本、可用范围包含你自己，机器人能力在应用功能里启用。

### 3. 一键跑（推荐）

```bash
python3 -m y2f all
```

没有 `config.json` 时自动进入**配置向导**：逐项问 App ID、语雀库地址、
飞书 Wiki 链接（粘贴整条链接自动解析 token）、预期篇数，生成配置后
直接跑八阶段全流程，进度按阶段/库实时显示。App Secret 运行时隐藏输入，
不进配置文件。先试迁单库：`python3 -m y2f --book <slug> all`。

全流程里 repair/cleanup **只干跑出清单，绝不自动删除**。跑完核对清单后依次：

```bash
python3 -m y2f repair --one   # 先修一块公式，人工看渲染
python3 -m y2f repair --yes   # 确认后全修
python3 -m y2f cleanup --yes  # 清云盘副产品（进回收站）
python3 -m y2f verify         # 最终对账：污染/无效公式/残留应为 0
```

中途失败会停在当前阶段并告诉你修什么、重跑哪条；已完成的阶段/库
靠断点状态跳过，重跑 `all` 即续，不会重复导入。

不想用向导也可手动配置：`cp config.example.json config.json` 后填写，
或单独跑向导 `python3 -m y2f init`；先体检用 `python3 -m y2f preflight`
（逐项 ✗/⚠ + 修复指引）。

### 4. 可视化界面（可选）

```bash
python3 -m y2f gui
```

只绑定 127.0.0.1、自动打开浏览器：表单填配置、点按钮跑阶段/全流程、
进度与日志实时显示，删除类操作先展示干跑清单、二次确认才执行。
Secret 只在浏览器密码框与本机进程内存，不落盘。

![可视化界面](docs/gui.svg)

### 导出后端二选一：yuque-dl（推荐）或 wandao

config 里 `"export_backend": "yuque-dl"` 即切换（默认 `wandao` 兼容旧配置）。
yuque-dl 后端免 Chrome、免填命令模板，只需要 Node.js 和语雀 cookie：

```bash
npx -y yuque-dl --version          # 验证可用（或 npm i -g yuque-dl）
python3 -m y2f inventory           # 先盘点：库/篇数/日期/死链，自动对账 expected_docs
python3 -m y2f export              # 逐库下载到 data/export/<slug>
```

cookie 获取：浏览器登录语雀 → F12 → Application → Cookies →
`www.yuque.com` → `_yuque_session` 的值。运行时隐藏输入粘贴，
或 `read -s YUQUE_SESSION; export YUQUE_SESSION`（不进 shell 历史）。
**cookie 永不写进 config/日志/manifest（日志自动脱敏），用完退出语雀
重新登录即轮换失效。** 官方 Personal Access Token 需要语雀会员，
所以走 cookie；内部接口可能随语雀改版失效，这是主要维护风险。

yuque-dl 导出布局会自动归一化：父文档是子目录 `index.md`、文件名为
`标题_slug.md`、库根 `index.md` 是目录页（不算文档）、`attachments/`
保留但不进导入/发布集。`yuque_dl.ignore_img` 默认 true（图片留 CDN
链接，发布时加 `referrerpolicy="no-referrer"` 绕防盗链）。

### 同步规则（双目标不同口径）

`config.rules.github` / `config.rules.feishu` 分别配置，示例见
config.example.json：

- `include_books`：`"all"` 或 slug 列表；`exclude_books`：黑名单
  （如飞书全同步但排除日常经验/job，GitHub 只进技术库）
- `book_years`：按库年份过滤，如 `{"text": {"only_year": 2026}}`
  只进 2026 年文档（日期来自 inventory 盘点）
- `exclude_title_contains` / `exclude_titles` / `include_titles`（白名单例外）
- 敏感扫描：手机号/邮箱/身份证/求职备考/代理 VPN/内网飞书链接/疑似凭据
  命中产出 flagged 清单落 `state/manifests/`，逐篇人工拍板；
  GitHub 发布默认排除标记篇，飞书私有镜像默认照常导入
  （`rules.feishu.exclude_flagged=true` 可改）
- `rules.github.scrub_keywords`：脱敏断言词表，生成站点任一页面命中
  直接构建失败、不推送

### 发布到 GitHub Pages

```bash
python3 -m y2f publish-github          # 生成静态站到 github.out_dir（干跑）
python3 -m y2f publish-github --push   # 分批提交推送到 github.repo_dir
```

文章页全文站内阅读（KaTeX 公式、代码块、表格横滚、图片懒加载），
索引按时间逆序 + 年份归档分组，不留语雀回链（文内自链改站内链）。
`github.repo_dir` 指向本地已克隆的 `<user>.github.io` 仓库；
推送按 `github.chunk_bytes`（默认 1.2MB）分批提交，避免单次请求过大被拒。
站点标题/作者在 `config.github` 配置，模板通用不绑个人。

### 配置说明

`expected_docs` 必填（语雀里数一下）：它是删除/修复熔断的对账基准，
没填时 `repair/cleanup --yes` 会被拒绝执行。
App Secret **不要**写进 config、也不要 `export X=明文`（进 shell 历史）：
不设环境变量时运行时会隐藏输入提示；要设就用 `read -s FEISHU_APP_SECRET; export FEISHU_APP_SECRET`。

`commands.export/import` 是 wandao 命令模板（占位符 `{slug}` `{yuque_url}`
`{out_dir}` `{src_dir}` `{wiki_root_token}` `{image_max_width}`），
按你的 wandao 版本实际参数填——**这是上手最大卡点**：wandao 命令行参数
随版本变化，本仓库不臆造命令。先在终端手动跑通一条单库导出/导入命令，
再把跑通的命令改成模板。占位符没填时 preflight 会直接报出来。
export 模板必须带 `--skip-attachments`
（流水线会强制检查）；import 建议 `--image-max-width 760`。

之后定期 `python3 -m y2f backup` 把飞书回导出本地（图片硬链接复用上一份，
保留最近两份），本地目录可直接用 Obsidian「打开文件夹作为仓库」。

## 安全红线（硬编码护栏）

- **删除/修改默认干跑**，`--yes` 才执行；删除清单先落盘 manifest 再动手。
- **正式库文档 ID 全集永远排除**在删除目标外；正式库节点数异常偏少直接熔断中止。
- 云盘根目录项数超熔断线、额外 Wiki 与正式库重合、无法安全重建的公式块——全部中止不硬干。
- DELETE 网络超时结果未知，**不盲目重试**，靠复跑干跑对账；删除进回收站可恢复。
- App Secret 只走环境变量/终端隐藏输入，不落盘、不进日志；写进 config.json
  会被校验拒绝。manifest 含文档标题/token，只存本地 state/，不要外发。
- cleanup 默认只删与正式库标题对应的 .md 源文件，根目录无关 .md 保留
  （确信全是副产品才开 `cleanup.delete_all_root_md`）。
- 语雀登录用隔离
  Chrome profile（`state/wandao`），登录 profile 本身就是凭证，迁移完删掉。
- 导入非幂等：重复导入会产生重复文档，靠断点状态 + verify 重名扫描兜底。

## 保真度（诚实版）

| 内容 | 结果 |
|---|---|
| 正文/标题/列表/代码（带语言）/图片 | 基本完整 |
| 行内公式 | 完整（尾随反斜杠、字面残留有 repair 兜底） |
| 块公式 | 降级为行内，多行推导变形 |
| 附件 | 文件留在本地备份，飞书内链接变死链 |
| 画板/思维导图/视频/卡片 | 降级为链接或占位 |
| 表格 | 合并单元格丢失；电子表格公式变文本 |
| 嵌套列表/引用格式 | 部分压平/丢失 |
| 粗体 | 预处理去粗（导入器残留处理差，主动取舍） |
| yuque-dl 后端 | 全文 Markdown 完整；图片默认留 CDN 链接（发布加 no-referrer 绕防盗链）；附件下载到 attachments/ 不进导入集；父文档为子目录 index.md |
| 飞书回导出 | 代码语言、`$$` 块公式可能丢失；目录层级压平为单层文件；电子表格/多维表等非 docx 节点跳过（计数会报告）；未转换块留 HTML 注释，可 grep 量化 |

## 踩坑表（每条都已变成护栏或文档）

| 坑 | 对策 |
|---|---|
| 引用块公式导出空白 | wandao 补丁（patches/） |
| 公式 `\\frac` 双重转义 | preprocess `$...$` 内 `\\`→`\` |
| `[yuqueinline](` 占位链接 | preprocess 改名 |
| 图片宽 1460 排版差 | import `--image-max-width 760` |
| WebP/TIF 图片压扁 | preprocess 转 PNG 并改引用 |
| `[hr]`/`****`/`**粗体**` 残留 | preprocess 清理（代码块外） |
| 删首个 H1 导入标题坏 | 保留 H1，重复标题是已知取舍 |
| 附件下载卡死；去掉 `--download-attachments` 无效（默认 true） | 必须 `--skip-attachments`，流水线强制检查 |
| attachments 目录导入成污染节点 | repair 子树最深优先删除 |
| 公式尾随 `\ ` 报「无效公式」 | repair 只修单尾随反斜杠，普通尾随空格不动 |
| 字面 `$...$` 残留 | repair 拆 text_run 建 equation；带链接的块中止人工看 |
| Wiki 节点分页上限 50 / blocks 500 | 客户端硬编码 |
| Wiki 节点 DELETE 接口不可用（131002） | 走 Drive 文件删除接口 |
| Wiki 根节点删不掉（1061001） | 跳过，界面手动删空壳空间 |
| 云盘根目录残留几百项源文件 | cleanup 分类清理，正式库 ID 排除 |
| DELETE 超时盲目重试 | 记 unknown，复跑干跑对账 |
| 凭证明文落盘 | 密钥不落盘、隔离目录、迁完删登录态 |
| 官方 PAT 要会员 | 改走 cookie（yuque-dl），用完登出轮换 |
| 公式 `\left\[` 转义括号 | preprocess/publish 改普通括号，KaTeX 才认 |
| 公式 `\color{c}{x}` 两参 | 改 `\textcolor{c}{x}`；行内 `\tag` 删除 |
| 语雀 CDN 图片防盗链 403 | 发布页图片加 `referrerpolicy="no-referrer"` |
| 整站一次推送请求过大 413 | publish 按 1.2MB 分批提交推送 |
| 语雀已删文档留死链 | inventory 对比上次盘点 + 回收站检测 |

## FAQ

**语雀要付费 Token 吗？** 官方 Personal Access Token 需要语雀会员，
本项目不用它。yuque-dl 后端用浏览器 cookie（`_yuque_session`）下载，
wandao 用隔离 Chrome profile 登录后走内部接口导出。
内部接口可能随语雀改版失效，这是主要维护风险。

**cookie 安全吗？** cookie 等同登录凭证：只从环境变量/隐藏输入读、
不落盘、日志脱敏、用完登出轮换。不要把 cookie 发给任何人、
不要写进 config（校验会拒绝 `yuque_session`/`cookie` 字段）。

**两个目标口径不一样怎么办？** 这正是 rules 的用途：飞书私有镜像
全进（含生活库也行），GitHub 公开子集按库/年份/标题过滤 +
敏感扫描拦截 + 脱敏断言，同一份导出两套口径。

**能增量同步吗？** 不能。这是迁移+定期全量备份，不是双向同步。
飞书当日常主力，本地备份对冲锁仓。

**导入一半失败怎么办？** 重跑 import，已完成的库自动跳过；
单库内失败看 wandao 自身 checkpoint。导入前确认目标 Wiki 为空。

**删错了怎么办？** cleanup/repair 的删除都进飞书回收站，manifest 里有完整清单。

**为什么不用 wandao 桌面版？** macOS Release 未签名未公证；源码命令行
路线可审计、无遥测、凭证位置可控。

## 测试

```bash
python3 -m unittest discover tests -v   # mock 飞书 API，零联网
```

覆盖：干跑不删、正式库排除、子节点先于父节点、计数熔断、公式判定与重建、
预处理规则、blocks→Markdown 转换、repair/verify/backup 全流程 mock。

## License

MIT，见 [LICENSE](LICENSE)。本仓库不含 wandao 代码（AGPL-3.0），仅编排调用，
使用时请同时遵守 wandao 的许可证。
