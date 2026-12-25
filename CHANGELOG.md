# Changelog

## Unreleased（升级 B：双目标同步）

- 新增 yuque-dl 导出后端（`export_backend: "yuque-dl"`）：cookie 下载免
  Chrome/命令模板，cookie 只走环境变量/隐藏输入、日志脱敏、用完轮换提醒；
  wandao 后端保留为默认兼容旧配置
- 新增 `inventory` 阶段：语雀内部 API 只读盘点（库/篇数/文档创建日期），
  自动对账 expected_docs、检测已删文档（回收站），日期供年份过滤与归档
- 新增同步规则层 `rules.github` / `rules.feishu`：整库/排除库/按年挑/
  标题排除/白名单；敏感扫描（个人信息/求职/代理/内网链接/疑似凭据）
  产出 flagged 清单，GitHub 默认不上站、飞书默认照常导入
- 新增 `publish-github` 阶段：静态站生成（全文站内阅读、KaTeX、图片
  no-referrer、时间逆序索引+年份归档、无语雀回链、脱敏断言），
  可选分批 git 推送（默认干跑）
- 公式修复：`\left\[` 转义括号、`\color`→`\textcolor`、行内 `\tag`/`\label`
- 文档：双目标流程图、yuque-dl 快速开始与 cookie 获取/轮换、
  PAT 需会员 FAQ、规则与发布配置示例
