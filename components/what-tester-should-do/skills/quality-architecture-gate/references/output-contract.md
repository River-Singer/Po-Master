# 测试报告输出契约

## 1. 根目录

所有测试产物必须写入被测项目根目录下的统一 skill invocation 根：

```text
<project-root>/outputs/skill-invocations/
```

若该目录不存在，允许新建。不得把报告散落到项目根目录、`outputs/` 的
其他子树、`src/`、`tests/` 或临时下载目录。

## 2. 执行目录命名

每次执行必须新建独立目录：

```text
YYYYMMDD-HHmmss-quality-architecture-gate
```

示例：

```text
outputs/skill-invocations/20260728-103015-quality-architecture-gate/
```

规则：

- 时间使用执行机器的本地时间；
- 年、月、日、时、分、秒均补零；
- 同一次验收的所有产物必须写入同一目录；
- 不得覆盖历史报告；若同一秒目录已存在，应追加 `-02`、`-03` 等序号；
- 不使用空格、中文、冒号或平台不兼容字符。

## 3. 强制文件

```text
outputs/skill-invocations/<timestamp>-quality-architecture-gate/
├── planning/
│   ├── pre-test-analysis.md
│   ├── test-cases.md
│   └── test-scope-confirmation.md
├── result-check.md
├── final-report.html
├── report-data.json
└── invocation.json        # pomaster 索引回执（--finalize-invocation 生成，见下）
```

### `invocation.json`

由 `render-final-report.mjs --finalize-invocation --task-id <id> --review-range <range> --repository-revision <rev>` 生成，
不手写：`artifact_roles` 声明 `result-check.md`（report）与 `final-report.html`（summary），两者及 `report-data.json`
（`source_digest`）的 sha256 由脚本计算，`result` 由 `decision.status` 映射（PASS→passed、FAIL/BLOCKED→blocked、
NOT_APPLICABLE→not_applicable、其余→needs_review）。报告修改后必须重跑以刷新哈希，否则统一索引判 `stale`。

### `result-check.md`

完整技术验收记录，必须包含：

- 事前、事中、事后生命周期；
- CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF 类别确认与执行统计；
- 控件数据流静态审计与运行时补证的独立分母、结论、盲区和证据；

- 验收边界；
- 执行命令与真实退出状态；
- 架构边界检查；
- 分层测试结果；
- 覆盖率；
- API 契约与前后端职责；
- 架构臃肿和用户体验；
- E2E/冒烟；
- P0-P3 问题；
- 未验证项；
- 放行结论与修复计划。

### `final-report.html`

面向项目经理、架构 Owner、测试和管理层的最终汇报。必须：

- 为单文件 HTML，可离线打开；
- 不依赖 CDN、远程字体或外部 JavaScript；
- 首屏展示结论、可进入阶段、P0-P3 数量和一句话结论；
- 汇总已确认测试类别、各类别执行统计、质量门禁、覆盖率、架构、API 边界、性能体验和核心链路；
- 独立展示 `CONTROL_DATA_FLOW_STATIC` 与 `CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION`，并明确静态通过不代表运行时成功；
- 展示 P0/P1 问题和优先修复动作；
- 明确未验证项，禁止把未执行内容显示为通过；
- 支持浏览器打印或导出 PDF；
- 不嵌入 Token、密码、Cookie、完整敏感响应或生产数据。

### `report-data.json`

机器可读的报告数据源。HTML 应由该文件生成或与其保持一致。`render-final-report.mjs` 渲染前校验形状：`schemaVersion` 必须在白名单内（当前 `1.1`），且必须有 `lifecycle.phase`、`testScope.categories[]`、`decision.status`、`counts.p0`–`counts.p3`（数字）、`controlDataFlow.static` 与 `controlDataFlow.runtimeConfirmation`；不满足 exit 3，历史报告可加 `--lenient` 只告警。至少包含：

- 项目、分支、提交、环境和执行时间；
- 生命周期阶段、范围版本和用户确认记录；
- CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF 类别选择、子范围和执行统计；
- BUSINESS 业务用例统计；
- `controlDataFlow.static` 与 `controlDataFlow.runtimeConfirmation` 的候选、确认、执行、结论和证据；
- 总体结论和放行阶段；
- P0-P3 计数；
- 各质量门禁状态；
- 覆盖率；
- 关键问题；
- 未验证项；
- 产物相对路径。

#### `controlDataFlow`（控件数据流审计，可选但前端审计启用时必填）

```json
"controlDataFlow": {
  "status": "NOT_RUN",
  "summary": "尚未执行控件数据流审计。",
  "static": {
    "scopeId": "CONTROL_DATA_FLOW_STATIC",
    "status": "NOT_RUN",
    "candidate": 0,
    "confirmed": 0,
    "executed": 0,
    "proven": 0,
    "broken": 0,
    "unknown": 0,
    "notApplicable": 0,
    "evidence": null,
    "blindspots": []
  },
  "runtimeConfirmation": {
    "scopeId": "CONTROL_DATA_FLOW_RUNTIME_CONFIRMATION",
    "status": "NOT_RUN",
    "candidate": 0,
    "confirmed": 0,
    "executed": 0,
    "passed": 0,
    "failed": 0,
    "blocked": 0,
    "notRun": 0,
    "evidence": null
  }
}
```

`status` 使用既有报告状态。静态 `proven` 只表示结构链闭合；runtime 未确认或未运行时必须保持 `NOT_RUN` / `SKIPPED_BY_CONFIRMATION`，不得由静态结果推导为 `PASS`。`unknown`、blindspot 和 runtime-only 清单必须同时进入未验证项。

#### `effectiveCode`(有效代码量,可选)

事后阶段完成 CODE 类别执行、并拿到 coverage summary 后,`report-data.json` 必须写入 `effectiveCode` 字段:

```json
"effectiveCode": {
  "statements": 1234,
  "source": "coverage/coverage-summary.json",
  "tool": "c8"
}
```

字段语义:

- `statements`:覆盖率工具报告的 statements 总数(int),或 `"no-runtime-data"`(未执行 CODE 类别、无 coverage summary 时);
- `source`:coverage summary 的项目相对路径,或 `null`;
- `tool`:`c8` / `istanbul` / `pytest-cov` / `jacoco` / `none`。

**口径**:严格取自覆盖率工具输出的 statements 计数,声明类文件排除策略沿用 `references/coverage-policy.md §3`(不重造 AST)。事后报告在展示覆盖率(百分比)的同时,以 `effectiveCode.statements` 作为"执行类代码规模"绝对基数,让读者判断覆盖率数字是否覆盖了足够体量的代码。旧报告 schema 无此字段仍可解析(向后兼容)。

#### `performanceReport`(性能报告,可选)

性能工程测试(PERFORMANCE 类别)执行后,`report-data.json` 应写入 `performanceReport` 字段,并最终渲染为 `final-report.html` 的 §6 性能报告章节:

```json
"performanceReport": {
  "status": "NOT_RUN",
  "summary": "",
  "sections": [
    {"id": "bundle", "title": "Bundle 分析", "status": "NOT_RUN", "metrics": {}, "summary": "..."},
    {"id": "page-load", "title": "页面加载", "status": "NOT_RUN", "metrics": {}, "summary": "..."},
    {"id": "browser-runtime", "title": "浏览器运行", "status": "NOT_RUN", "metrics": {}, "summary": "..."},
    {"id": "memory", "title": "内存", "status": "NOT_RUN", "metrics": {}, "summary": "..."},
    {"id": "big-data", "title": "大数据性能", "status": "NOT_RUN", "metrics": {}, "summary": "..."},
    {"id": "weak-network", "title": "网络性能", "status": "NOT_RUN", "metrics": {}, "summary": "..."}
  ]
}
```

字段语义:

- `status`:整体性能结论(`PASS` / `WARNING` / `BLOCKED` / `NOT_RUN`),取各章节最坏值;
- `summary`:一句话结论;
- `sections[]`:6 个章节(Bundle 分析 / 页面加载 / 浏览器运行 / 内存 / 大数据性能 / 网络性能,对应 `doc/log-20260806.md` §六),每项含 `id` / `title` / `status` / `metrics` / `summary`。

**口径**:Bundle 分析可由 `scan_frontend_performance.py` 采集 `dist/` 产物(bundle 大小 / chunk 数,对比 `performance-budget.yaml`);浏览器运行 / 内存 / 大数据 / 网络需接入 Playwright / Lighthouse / Chrome DevTools Protocol 等工具(重依赖,按需接入)。性能预算按页类型差异化(`performance-budget.yaml`);分层性能责任见 `31-performance-protocol`。`NOT_RUN` 不计入通过率,也不得在 HTML 中显示为绿色通过。旧报告 schema 无此字段仍可解析(向后兼容)。

## 4. 推荐证据目录

有证据时使用以下结构；没有对应证据时可以不创建空文件，但建议保留目录：

```text
outputs/skill-invocations/<timestamp>-quality-architecture-gate/
└── evidence/
    ├── logs/          # lint、typecheck、build、test、E2E 等日志
    ├── coverage/      # coverage-summary、lcov、HTML coverage
    ├── screenshots/   # 页面、错误、视觉和 E2E 截图
    ├── network/       # HAR、失败请求、接口扇出摘要
    └── artifacts/     # bundle、Lighthouse、axe、架构扫描等产物
```

证据必须在 `result-check.md` 和 `final-report.html` 中使用相对路径引用，确保整个报告目录移动后仍可查看。

## 5. 写入顺序

1. 开始事前分析时创建报告目录和 planning 文件；
2. 初始化 `report-data.json`，状态为 `UNVERIFIED`；
3. 每完成一个门禁，立即记录真实结果和证据；
4. 生成完整 `result-check.md`；
5. 根据最终 `report-data.json` 生成 `final-report.html`；
6. 重新读取三个强制文件，检查结论、数字和问题 ID 一致；
7. 最终回复只报告目录路径、结论和关键阻断项，不在聊天中复制整份报告。

## 6. 状态枚举

总体结论：

- `PASS`：通过；
- `CONDITIONAL_PASS`：有条件通过；
- `FAIL`：不通过；
- `UNVERIFIED`：无法判定。

单项门禁：

- `PASS`；
- `WARN`；
- `FAIL`；
- `NOT_RUN`；
- `NOT_APPLICABLE`。

`NOT_RUN` 不得计入通过率，也不得在 HTML 中显示为绿色通过。

## 7. Git 和清理策略

- 默认不擅自修改 `.gitignore`；
- 若项目不希望提交 skill 调用报告，可建议忽略
  `outputs/skill-invocations/` 或本次
  `*-quality-architecture-gate/` invocation 目录；不得因此笼统忽略由
  BP/frontend/backend owner 管理的其他 `outputs/**`；
- 若报告属于发布审计证据，可由项目 Owner 决定纳入制品库或归档系统；
- Skill 不得自动删除历史报告。
