---
sop_node: N5
triggers:
  - 前端质量门禁
  - 提测前
  - 联调前
  - 发布前
  - 质量闭环
  - 前端测试计划
  - 测试范围
  - CODE ARCH SMOKE BUSINESS NF
  - frontend quality gate
  - pre-release gate
  - test plan
owner_component: null
external_dependencies:
  - Node.js
  - ESLint
  - Vitest
  - Playwright
  - dependency-cruiser
  - Lighthouse
---

# frontend-quality-architecture-gate（中文影子文档）

## 一句话摘要

事前-事中-事后三阶段闭环的前端质量/架构综合验收，覆盖 CODE / ARCH / SMOKE / BUSINESS / NF 五类，含 4 个 mjs 脚本与 HTML 报告模板。

## 适用场景

- 提测前：走一遍 test plan、test scope confirmation，把要测的范围与现有测试资产对齐
- 联调前：架构膨胀检查、前后端边界扫描、覆盖率门禁
- 发布前：五类综合验收 + 最终 HTML 报告出具

## 产出契约

- **输入**：业务文档 + 源码 + 契约（可选：已有 `quality-gate.config.json`）
- **产出**（相对项目根，本 skill 会在项目内写入）：
  - `final-report.html`
  - `frontend-quality-gate-report.md`
  - `test-plan.md`
  - `test-cases.md`
  - `pre-test-analysis.md`
  - `test-scope-confirmation.md`
- **调用方式**：本 skill 内附 4 个 Node 脚本（`scripts/coverage-gate.mjs` / `import-boundary-scan.mjs` / `create-report-output.mjs` / `render-final-report.mjs`），**由主 agent 与用户显式确认后 node 执行**。pomaster 不主动 npm/node。
- **禁止**：本 skill 不允许自动 `npm install`；所有依赖项必须由项目自带

## 与 pomaster 组件的边界

- 与 `what-frontend-coding-should-do` 的 `maintain` 模式不冲突：前者是"发布前门禁"，后者是"发布后 Anatomy 维护"
- 本 skill 的 test-plan / test-scope 与 `what-frontend-coding-should-do` 生成的 verification-snapshot 是**互补关系**，不是替代关系
- 若项目已有 `frontend-hard-spec` 通用规范注入，本 skill 的 ARCH 检查会读取 `.trellis/spec/frontend/` 作为基线，不重复定义

## overlaps_with

- 待 PR-3 挂入 `vue-testing`、`webapp-testing` 后在此标记：三者关系是"级联而非替代"——vue-testing 是知识清单、webapp-testing 是 Playwright 冒烟、本 skill 是三阶段综合门禁

## 外部依赖警告

- Node.js 必须已安装；主 agent 需确认版本满足 skill 内 scripts 的 ESM 要求
- ESLint / Vitest / Playwright / dependency-cruiser / Lighthouse 项目**自带才用**，不满足项则该类检查降级为 skip 并在报告标记
