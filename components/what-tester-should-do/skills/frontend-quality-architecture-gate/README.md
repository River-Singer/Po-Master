# frontend-quality-architecture-gate

一个面向企业前端项目的综合质量门禁 Skill。

它采用事前、事中、事后闭环。事前先读取业务文档并生成业务测试用例，开始执行前由用户确认本轮启用的测试类别与子范围：

- `CODE`：纯代码与工程质量测试；
- `ARCH`：架构与前后端边界审查；
- `SMOKE`：冒烟测试；
- `BUSINESS`：文档驱动业务测试；
- `NF`：非功能专项测试。

随后按项目目录层执行差异化检查：

- 架构边界和依赖方向；
- app/platform/api/domain/feature/shared/page/generated 分层测试；
- Vitest/Istanbul 覆盖率与变化覆盖率；
- OpenAPI/DTO/API adapter 契约；
- 前端与后端职责；
- 架构臃肿、重复抽象和认知成本；
- 包体积、请求瀑布、主线程和用户体验；
- Playwright E2E 与部署后冒烟；
- 发布阻断结论。

## 调用

```text
/frontend-quality-architecture-gate
```

示例：

```text
请使用 frontend-quality-architecture-gate 检查当前 Vue 项目。
先读取业务和架构文档，生成 BUSINESS 业务测试用例与五类候选测试范围；
在执行任何命令前，先让我确认本轮启用 CODE、ARCH、SMOKE、BUSINESS、NF 中的哪些类别及其子范围。
```

## 文件

- `SKILL.md`：完整执行协议；
- `references/layer-test-matrix.md`：按目录层测试矩阵；
- `references/coverage-policy.md`：覆盖率门禁；
- `references/frontend-backend-boundary.md`：前后端职责判定；
- `references/architecture-bloat-ux-checks.md`：架构臃肿与体验检查；
- `references/vue-vite-nginx-checks.md`：Vue/Vite/Nginx 专项；
- `templates/frontend-quality-gate-report.md`：报告模板；
- `templates/test-plan.md`：变更驱动测试计划；
- `scripts/import-boundary-scan.mjs`：零依赖 import 边界初筛；
- `scripts/coverage-gate.mjs`：覆盖率阈值检查；
- `config/quality-gate.example.json`：默认配置示例。

- `references/test-scope-taxonomy.md`：测试类别与确认模型；
- `references/test-lifecycle-and-scope-confirmation.md`：三阶段生命周期与强制确认门。
