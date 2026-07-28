---
sop_node: N0
triggers:
  - 仓库审查
  - 项目结构审查
  - 目录结构
  - 代码结构合理性
  - 十轴模型
  - repo audit
  - project structure
  - directory review
owner_component: null
external_dependencies: []
---

# check-project-structure（中文影子文档）

## 一句话摘要

用「十轴模型」对一个仓库做结构合理性审查，输出结构化 Markdown 审查报告。

## 适用场景

- 冷启动或接手一个陌生仓库时，先判断这个仓库整体是否遵循 AI 时代 SDLC 的目录/文件公约
- 立项前评估 "这个 repo 是否具备接入 pomaster / Trellis 的基础卫生"
- Frontend Maintain 前的一次快速 sanity check（可选前置于 N6）

## 产出契约

- **输入**：项目根目录
- **输出**：一份结构化 Markdown 审查报告，包含每个"轴"的评分与关键发现
- **无副作用**：不写盘、不改代码、不调用外部命令；纯 prompt 型 skill

## 与 pomaster 组件的边界

- 不与任何 5-slot component 冲突；N0 节点本身就没有 owner component
- 若 `.trellis/spec/` 已存在，本 skill 只做"读取并核对"，不覆盖也不写入
- 与 `what-frontend-coding-should-do` 的差异：本 skill 是**全仓库**结构审查（跨 backend/frontend/doc/config），后者是**前端专项**代码解剖

## overlaps_with

- 无（PR-1 只挂 N0 一个 skill）

## 外部依赖警告

无。可直接使用。
