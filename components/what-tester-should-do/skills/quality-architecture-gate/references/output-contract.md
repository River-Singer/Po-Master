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
└── report-data.json
```

### `result-check.md`

完整技术验收记录，必须包含：

- 事前、事中、事后生命周期；
- CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF 类别确认与执行统计；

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
- 展示 P0/P1 问题和优先修复动作；
- 明确未验证项，禁止把未执行内容显示为通过；
- 支持浏览器打印或导出 PDF；
- 不嵌入 Token、密码、Cookie、完整敏感响应或生产数据。

### `report-data.json`

机器可读的报告数据源。HTML 应由该文件生成或与其保持一致。至少包含：

- 项目、分支、提交、环境和执行时间；
- 生命周期阶段、范围版本和用户确认记录；
- CODE/ARCH/SMOKE/BUSINESS/PERFORMANCE/SECURITY/COMPATIBILITY/NF 类别选择、子范围和执行统计；
- BUSINESS 业务用例统计；
- 总体结论和放行阶段；
- P0-P3 计数；
- 各质量门禁状态；
- 覆盖率；
- 关键问题；
- 未验证项；
- 产物相对路径。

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
