# 经典全量迁移流水线（`y2f` / `wandao` 兼容模式）

> **新用户请直接看主 [README.md](../README.md) 使用 `./yuque-sync setup`（3 步极速上手，全自动增量同步）。**  
> 本文保留初版 `y2f`（零第三方依赖、Python 3.10+ 标准库）的 8 阶段整库冷迁移说明，适合需要 `wandao` 后端或离线 GUI 向导的老用户。

## 流程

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

## 快速开始

```bash
python3 -m y2f all                  # 无 config.json 时自动进入交互配置向导
python3 -m y2f --book <slug> all    # 单库试迁
python3 -m y2f gui                  # 本地可视化界面（仅绑 127.0.0.1）
python3 -m y2f preflight            # 环境/权限检查
python3 -m y2f inventory            # 语雀盘点（库/篇数/日期/死链）
python3 -m y2f backup               # 飞书回导出本地 Markdown
```

修复与清理（默认干跑，核对清单后再 `--yes`）：

```bash
python3 -m y2f repair --one         # 先修一块公式验证渲染
python3 -m y2f repair --yes         # 确认后全修
python3 -m y2f cleanup --yes        # 清云盘副产品（进回收站）
python3 -m y2f verify               # 最终对账
```

## 使用 wandao 后端注意事项

仅使用源码并应用公式补丁（说明见 [patches/README.md](../patches/README.md)）：

```bash
git clone https://github.com/tllovesxs/wandao
cd wandao && git apply ../patches/wandao-blockquote-formula.patch && cd ..
```

- 禁止使用未签名的桌面安装包；**永远不要打开 wandao 插件中心**。
- `commands.export` 模板必须带 `--skip-attachments`；建议 `import` 带 `--image-max-width 760`。
- `config.json` 中不要填写明文 App Secret 或 Cookie，由环境变量或运行时隐藏输入提供。

## 轻量化静态站发布（无 Node.js）

```bash
python3 -m y2f publish-github          # 干跑生成至 github.out_dir
python3 -m y2f publish-github --push   # 分批提交推送至 github.repo_dir
```
