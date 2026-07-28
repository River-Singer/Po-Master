---
name: what-documenter-should-do
description: "Route documentation and artifact-generation sub-skills for enterprise Web delivery. Use when the user requests docx/pdf/pptx/xlsx generation or CRUD, release notes, internal communications, GIF/motion assets, or web artifact bundling. This role owns no `outputs/**` write authority; it exposes a curated sub-skill catalog for main-agent-mediated invocation. PR-1 seeds the role empty; sub-skills are added in PR-2."
---

# What Documenter Should Do

文档与交付物 role component。承接**开发后期与收尾阶段的文档/交付物类工作**：Office 文档（docx/pdf/pptx/xlsx）读写、协作写作、内部沟通稿（release note、公告、周报）、artifact 打包与分发。这些工作发生在前端 Maintain 之后、Native Closeout 之前，与 Anatomy 维护并行。

本 component **不持有 `outputs/**` 写权限**，也不改 `.trellis/spec/**`。它维护 `skills/` 子目录作为 sub-skill 目录，PR-1 阶段该目录仅含 `.gitkeep`，PR-2 起挂入 7-8 个交付物 skill。

## SOP 节点归属

- **主责节点**：N7（文档与交付物，与 N6 前端维护并行）
- **关联横向切面**：无

## Sub-skill 索引

（PR-1 阶段本 role 的 `skills/` 目录为空。后续 PR-2 计划挂入的 skill：）

- `docx` — Word 文档读写（含 openpyxl / python-docx / pandoc）
- `pdf` — PDF 抽取与生成（含 pypdf / markitdown）
- `pptx` — PowerPoint 读写
- `xlsx` — Excel 读写
- `doc-coauthoring` — 多人协作写作流程
- `internal-comms` — 内部沟通稿格式（announcement、weekly、all-hands）
- `slack-gif-creator` — Slack 短 GIF/动图生成（依赖 ImageMagick / ffmpeg）
- `web-artifacts-builder` — Web artifact 打包（shadcn/ui + tailwind bundle）

## 使用协议

1. 用户描述需求 → 主 agent 跑 `python scripts/router.py --intent "<用户原话>"`
2. router 若返回 `owner_component: what-documenter-should-do`，主 agent 读**本 SKILL.md** 获取 role 上下文
3. 定位到 `recommended_skills[]` 里的具体 sub-skill——**PR-1 阶段返回空**，则回退到主 agent 自读 `references/skill-index.md`
4. **不主动执行 sub-skill 内 scripts**：许多文档 skill 依赖 Python 包（openpyxl / python-docx / pypdf）或系统工具（pandoc / ffmpeg / ImageMagick），执行前需与用户确认环境

## 边界

- 不占任何 `outputs/**` 写权限（`active_roots: []`）
- 不生成 BP 蓝图 / 前端 brief / Anatomy
- 不重写 `FRONTEND-ANATOMY.md`（那是 `what-frontend-coding-should-do (maintain)` 的权限）——本 role 只对"外部交付物"产出
- 与 `frontend-hard-spec` 32-file-import-export-protocol、39-copywriting-protocol 的关系：hard-spec 规定"代码里如何处理文件与文案"；documenter 规定"如何从项目状态生成外部文档"

## 组件回执

按 pomaster 契约返回 `load_state: loaded` + `decision: no_relevant_impact`（PR-1 无实际 sub-skill 触发）。

## 参考

- [`../../references/sop-node-map.md`](../../references/sop-node-map.md)
- [`../../references/skill-catalog-contract.md`](../../references/skill-catalog-contract.md)
- [`../../references/skill-index.md`](../../references/skill-index.md)
