<div align="center">

# PoMaster

<p>
  <img src="https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/Tests-ratchet%20%E2%89%A51814%20passed-brightgreen" alt="Tests">
  <img src="https://img.shields.io/badge/Phase-11%20Done-blueviolet" alt="Phase 11 Done">
  <img src="https://img.shields.io/badge/SOP-Codex%20%2B%20Trellis-purple" alt="SOP Codex + Trellis">
</p>

<p><strong>SOP 与 Markdown 驱动的 Codex + Trellis 产品交付 skill 包</strong></p>
<p><em>A SOP-and-Markdown driven skill package for Codex + Trellis product delivery.</em></p>

<p>
  <a href="#中文文档"><img src="https://img.shields.io/badge/语言-中文-red" alt="中文"></a>
  <a href="#english-docs"><img src="https://img.shields.io/badge/Language-English-blue" alt="English"></a>
</p>

</div>

---

<h1 id="中文文档">📘 PoMaster 中文文档</h1>

<div align="center">

<p>
  <a href="#english-docs">🇺🇸 切换到 English</a>
</p>

</div>

## 目录

- [快速开始](#快速开始)
- [项目简介](#项目简介)
- [核心概念](#核心概念)
- [PoMaster 做什么](#pomaster-做什么)
- [当前成熟度快照](#当前成熟度快照)
- [能力拓扑图](#能力拓扑图)
- [门禁矩阵](#门禁矩阵)
- [输出文档体系](#输出文档体系)
- [后端治理](#后端治理)
- [使用流程](#使用流程)
- [仓库目录](#仓库目录)
- [本地开发环境安装](#本地开发环境安装)
- [验证](#验证)
- [发布到 Codex/Trellis 工作区](#发布到-codextrellis-工作区)
- [使用技能](#使用技能)
- [路线图](#路线图)
- [设计说明](#设计说明)

---

## 快速开始

```bash
# 1. 安装依赖
python -m pip install -r requirements.txt

# 2. 验证包结构与锁定
python scripts/verify_directory_lock.py
python scripts/validate_output_ownership.py

# 3. 运行全量测试并检查测试棘轮（通过数只升不降，见 tests/ratchet.json）
python -m pytest tests -q -p no:cacheprovider --junitxml .pytest_cache/pomaster-junit.xml
python scripts/check_test_ratchet.py --junitxml .pytest_cache/pomaster-junit.xml

# 4. 查看当前项目状态
python scripts/pomaster.py --project-root . --lane frontend status
python scripts/pomaster.py --project-root . --lane backend status
python scripts/pomaster.py --project-root . semantic-completeness

# 5. 先查看统一检查计划；只有显式选择并确认后才执行
python scripts/pomaster.py --project-root . --task-id TASK --review-range BASE..HEAD check
python scripts/pomaster.py --project-root . --task-id TASK --review-range BASE..HEAD --confirm check --select spec-intrusion
```

<blockquote>
💡 <strong>提示</strong>：所有 mutating 命令默认 dry-run；必须显式加 <kbd>--confirm</kbd> 才会真正写入。
</blockquote>

---

## 项目简介

PoMaster 是一个面向 Codex / Trellis 的企业级产品交付 skill 包。它不是前端框架、后端框架，也不是 Trellis 的替代品；它是一层严格的 SOP 编排：把业务真相、前端交付证据、后端契约响应、质量门禁和任务收尾回执放进各自可追责的 Markdown / YAML / JSON 轨道里。

它的核心审美很克制：不靠“记忆里的最佳实践”，而靠可读取、可复盘、可发布、可验证的 SOP 与文档契约驱动 agent 行为。

### 为什么需要 PoMaster？

| 问题 | PoMaster 的解决方式 |
| --- | --- |
| AI 容易越过业务边界做技术决策 | BP 拥有业务真相，技术方只能推导不能改写 |
| 前后端契约靠聊天记录维持 | frontend-backend-contract 是带哈希的确定性产物 |
| 页面组件随意新增 | 组件 / Pattern / Vendor Adapter 注册表 fail-closed |
| 状态、API、错误处理缺乏统一约定 | 状态机、API 需求、错误映射登记为治理事实源 |
| 交付证据散落在多处 | 输出按 `00_input / 10_planned / 20_verified / 30_generated / handoffs` 分层 |

---

## 核心概念

### 1. SOP 编排而非框架

PoMaster 不生成业务代码，也不替代 Trellis 的任务流。它规定“在什么节点、由谁、按什么契约、产出什么证据”，并把缺失证据视为阻断项。

### 2. 证据分层

| 层级 | 目录 | 权威来源 | 升级方式 |
| --- | --- | --- | --- |
| 输入 | `00_input/` | BP 蓝图、决策 delta | 人工确认 |
| 计划 | `10_planned/` | 编译器 derive + scaffold | 人工补充 |
| 验证 | `20_verified/` | 代码扫描 / 测试报告 / 运行证据 | 机器证据 |
| 生成 | `30_generated/` | 确定性编译 | 不可手工编辑 |
| 交接 | `outputs/handoffs/` | 跨角色协商结果 | 双方 receipt |

### 3. Fail-closed

任何 `TODO`、缺失注册表、过期哈希、未确认契约、未绑定原始证据的 `verified` 声明，都会明确阻断对应的 gate，而不是被忽略。

**拦内容不拦哈希。** 哈希相等只是传输校验，不是内容判定。维护时先比较磁盘上的已验证事实与上一事件（按上一事件声明的指纹版本），再判断本事件内部的变化：只有 provenance 变化（换 HEAD、换任务）是 `provenance-advance`；事实真的变了，带上 `--frontend-verification-evidence`、显式 `--actor` 与 `--reason` 并通过固定的内容复判，就作为 `evidence-advance` 写入不可变事件（含 `advance` 段：证据摘要、新旧锚点、受影响 ID、复判结果）；缺失记录用证据里的 `retirements[]` 显式退役。说不清的变化一律 fail closed，并给出 `reason_code`（`BOUNDARY_UNEXPLAINED` / `TAMPER_SUSPECTED` / `ADVANCE_EVIDENCE_REQUIRED` / `TAKEOVER_CANNOT_ADVANCE` …）、受影响 ID 与可直接复制的恢复命令。

### 4. 所有权边界

- **BP** 只负责业务真相。
- **Frontend** 负责技术推导、实现证据、UI/content truth 与 Anatomy。
- **Backend** 分四类权威：BP 事实、`.trellis/spec/backend/**` 后端代码规范基线、`outputs/backend/**` 与 handoff 机器证据、`.trellis/spec/guides/**` 中的项目说明/架构/后端 living manual。
- **Backend/API owner** 通过显式 receiver response 确认或拒绝 frontend contract baseline。
- **Trellis** 仍然是任务流转权威。

---

## PoMaster 做什么

PoMaster 协调九个固定组件：五个核心组件承载真实交付权责，四个角色组件挂载 SOP 节点级 sub-skill 目录但不拥有 `outputs/**` 写权限。

<table>
  <thead>
    <tr>
      <th>组件</th>
      <th>状态</th>
      <th>成熟度</th>
      <th>职责</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>what-bp-should-do</code></td>
      <td>active (package-internal authority fork)</td>
      <td><strong>HARDENED</strong></td>
      <td>将访谈、纪要、制度、草稿和业务样本规范化为可追踪 BP 蓝图。</td>
    </tr>
    <tr>
      <td><code>frontend-hard-spec</code></td>
      <td>vendored</td>
      <td><strong>MATURE</strong></td>
      <td>将通用前端工程协议安装进 Trellis specs。</td>
    </tr>
    <tr>
      <td><code>what-frontend-coding-should-do</code></td>
      <td>active</td>
      <td><strong>OPERATIONAL</strong></td>
      <td>准备前端交付计划（含六层页面组合治理 + API 需求登记），维护开发后的 Anatomy，扫描实现证据，并协调后端 handoff。</td>
    </tr>
    <tr>
      <td><code>what-backend-coding-should-do</code></td>
      <td>active</td>
      <td><strong>FOUNDATIONAL</strong></td>
      <td>准备、维护、收口后端实现指南，保留隔离的 frontend-contract receiver 模式，B0–B7 门禁可执行。</td>
    </tr>
    <tr>
      <td><code>backend-hard-spec</code></td>
      <td>vendored</td>
      <td>SCAFFOLDED</td>
      <td>安装并验证锁定的通用后端治理基线。</td>
    </tr>
    <tr>
      <td><code>what-architect-should-do</code></td>
      <td>role</td>
      <td>SCAFFOLDED</td>
      <td>架构选型、仓库结构审查、技术评估；挂载 <code>check-project-structure</code>、<code>foundation-governance</code>、<code>frontend-planner</code>、<code>architecture-advisor</code>、<code>entropy-audit</code>。</td>
    </tr>
    <tr>
      <td><code>what-tester-should-do</code></td>
      <td>role</td>
      <td>FOUNDATIONAL</td>
      <td>质量门禁、测试计划、spec replay 与调试 SOP。</td>
    </tr>
    <tr>
      <td><code>what-designer-should-do</code></td>
      <td>role</td>
      <td>SCAFFOLDED</td>
      <td>视觉设计与 handoff；已挂载 <code>visual-design-execution-pack</code>（原型->表现层提取 SOP，校验由 frontend component 承担），无 <code>outputs/**</code> 写权限。</td>
    </tr>
    <tr>
      <td><code>what-documenter-should-do</code></td>
      <td>role skeleton</td>
      <td>NOT_STARTED</td>
      <td>文档与交付物；当前是 PR-1 骨架，<code>skills/</code> 为空。</td>
    </tr>
  </tbody>
</table>

<p><code>状态</code>（vendored / active / role / role skeleton）只表示组件是否被挂载和可路由；<code>成熟度</code> 才表示内容做到多深。两者正交：vendored 组件可能 SCAFFOLDED（backend-hard-spec）也可能 MATURE（frontend-hard-spec），active 组件可能 NOT_STARTED（documenter）也可能 OPERATIONAL（frontend-coding）。成熟度定义见 <code>manifests/components.lock.yaml</code> 的 <code>maturity</code> 字段与 <code>tests/contracts/test_maturity_model.py</code>。</p>

---

## 当前成熟度快照

成熟度模型（7 级）与 `package_status` 正交，记录在 `manifests/components.lock.yaml` 的 `maturity` 字段：

| 级别 | 含义 |
| --- | --- |
| NOT_STARTED | 只有规划或骨架，无正式内容 |
| SCAFFOLDED | 已有目录、模板、Schema 和入口 |
| FOUNDATIONAL | 已有基础规则和最小流程 |
| PARTIAL | 部分场景可端到端运行 |
| OPERATIONAL | 核心流程可在真实任务上运行 |
| HARDENED | 经真实项目、测试和异常场景验证 |
| MATURE | 稳定、完整并可持续演进 |

当前快照（2026-08-27）：

- **已做深**：BP 蓝图编译（HARDENED）、前端 Hard Spec（MATURE）、前端交付生命周期（OPERATIONAL）。
- **已搭骨架并达到 FOUNDATIONAL**：后端 lifecycle（B0–B7 门禁 + verified artifacts 编译器）、测试角色。
- **已挂首个 sub-skill（SCAFFOLDED）**：视觉设计角色（`visual-design-execution-pack`，校验由 frontend component 承担）。
- **未动工**：文档交付角色（NOT_STARTED）。
- **治理内核演进已交付（2026-08-23 至 2026-08-27，11 个 PR）**：五态判定与 NO-OP receipt、L0-L4 规则分级、Permit 家族、六道 Gate pipeline、通用实体 Gate、维护决策投影、ACR 与 Deviation Permit、Architecture Challenge 与三方对账与 checkpoint、七级粒度塔与 Change Localization Chain、Evidence Level 与语义角色、Style-Blind 泄漏扫描（详见路线图 Phase 11 与 `references/governance-concept-ledger.yaml`）。

后端 Lane 虽已建立生命周期、模板、receiver 与语义门禁，但在真实后端项目施工前仍不应视为与前端同级成熟。

---

## 能力拓扑图

```mermaid
flowchart LR
  U["User intent / task delta"] --> R["router.py<br/>recommend only,<br/>never auto-invoke"]

  R --> N0["N0 仓库/需求审查"]
  R --> N1["N1 BP 蓝图"]
  R --> N2["N2 视觉 handoff"]
  R --> N3["N3 前端 prepare"]
  R --> N4["N4 实现/后端 lifecycle"]
  R --> N5["N5 质量与测试"]
  R --> N6["N6 前端 maintain/后端 receiver"]
  R --> N7["N7 文档交付"]
  R --> N8["N8 收尾"]
  R --> XDBG["X-DBG 调试"]

  N1 --> BP["what-bp-should-do<br/>outputs/bp/**"]
  N3 --> FH["frontend-hard-spec<br/>.trellis/spec/frontend/**"]
  N3 --> FE["what-frontend-coding-should-do<br/>outputs/frontend/**"]
  N4 --> BH["backend-hard-spec<br/>.trellis/spec/backend/**"]
  N4 --> BE["what-backend-coding-should-do<br/>outputs/backend/**"]
  N6 --> FE
  N6 --> BR["后端 receiver-only<br/>outputs/handoffs/backend-to-frontend/**"]
  N0 --> AR["what-architect-should-do<br/>check-project-structure / entropy-audit"]
  N5 --> QA["what-tester-should-do<br/>quality gate / replay / debug"]
  XDBG --> QA
  N2 --> DS["what-designer-should-do<br/>visual-design-execution-pack<br/>(无 outputs 写权限)"]
  N7 --> DOC["what-documenter-should-do<br/>role catalog, no outputs root"]
  N8 --> TR["Trellis 收尾<br/>update-spec / commit / finish-work"]

  BP --> FE
  FE --> BR
  BR --> FE
  BE --> TR
  QA --> TR
```

---

## 门禁矩阵

PoMaster 在证据模糊或过期时 fail closed。门禁分为前端 P0–P7、后端 B0–B7 与跨 lane 语义完整度三层。

<table>
  <thead>
    <tr>
      <th>Gate</th>
      <th>名称</th>
      <th>核心要求</th>
      <th>所属 Lane</th>
    </tr>
  </thead>
  <tbody>
    <tr><td>P0</td><td>业务基线有效</td><td>BP 蓝图 / delta 已确认</td><td>Frontend</td></tr>
    <tr><td>P1</td><td>技术评估与 UI/UX 就绪</td><td>技术评估、UI 内容、页面组合注册表完整</td><td>Frontend</td></tr>
    <tr><td>P2</td><td>实施授权</td><td>hard-spec 已注入、backend proposal 已确认；P2 收据与当前 confirmation/matrix 一致且未过期（共享判定 <code>p2_authorization_verdict</code>）</td><td>Frontend</td></tr>
    <tr><td>P3</td><td>前端实现完成</td><td>授权范围内代码与测试完成</td><td>Frontend</td></tr>
    <tr><td>P4</td><td>后端契约同步</td><td>backend handoff 与实际调用同步</td><td>Frontend</td></tr>
    <tr><td>P5</td><td>验证 sidecars 与 Anatomy 当前</td><td>20_verified sidecars + Anatomy 匹配当前 review range</td><td>Frontend</td></tr>
    <tr><td>P6</td><td>发布证据</td><td>联调 / 发布 / 回滚证据齐备</td><td>Frontend</td></tr>
    <tr><td>P7</td><td>文档收尾</td><td>Anatomy、receipt、维护清单当前</td><td>Frontend</td></tr>
    <tr><td>B0</td><td>业务基线有效</td><td>BP 基线 / delta 有效；声明的 BP SHA 沿 BP 发布事件链判定：当前→过，链上且后端未消费 BP ID→过（provenance-advance 提示），消费了 ID→拦并列出受影响 ID（粗模式），不在链上→拦（不可判）</td><td>Backend</td></tr>
    <tr><td>B1</td><td>后端计划就绪</td><td>架构、技术基线、API、DB、事务、安全、测试、发布计划存在</td><td>Backend</td></tr>
    <tr><td>B2</td><td>实施授权</td><td>Task 范围、hard-spec、API Proposal、P0 架构决策已确认</td><td>Backend</td></tr>
    <tr><td>B3</td><td>后端代码完成</td><td>code-anatomy + architecture-implementation-map 已 verified；每行结论恰为 matched 或 drifted（模板字面量 matched/drifted 被拒）</td><td>Backend</td></tr>
    <tr><td>B4</td><td>API 契约验证</td><td>api-implementation-map 引用 contract plan 并绑定 api-contract 证据；每行 Controller 坐标文件存在且含路由字面量，计划中的每个操作都有对应行</td><td>Backend</td></tr>
    <tr><td>B5</td><td>数据迁移验证</td><td>database-implementation-map 引用 schema plan 并绑定 migration-schema 证据；引用的迁移文件存在</td><td>Backend</td></tr>
    <tr><td>B6</td><td>运行与发布验证</td><td>runtime-deployment-map + test-evidence 已 verified；引用的测试文件存在且含所列用例名</td><td>Backend</td></tr>
    <tr><td>B7</td><td>文档收尾</td><td>drift-register 无 open 高风险 drift、Anatomy current</td><td>Backend</td></tr>
    <tr><td>SC</td><td>语义完整度</td><td>前后端 BP hash 对齐、backend response 已确认、P7/B7 通过</td><td>Cross-lane</td></tr>
  </tbody>
</table>

<p><strong>P2 只有一个判定。</strong>写入 hook（<code>frontend-write-gate.py</code>）、<code>task.py start</code> 的规划门禁、子代理门禁与根 <code>maintain</code> 调用同一个 <code>delivery_truth_contract.p2_authorization_verdict</code>，得到 <code>AUTHORIZED / NOT_AUTHORIZED / RECEIPT_UNBOUND / STALE / EXPIRED / TASK_MISMATCH / UNAVAILABLE</code> 之一；差异只在显式策略表 <code>P2_VERDICT_POLICY</code>：写入只接受 <code>AUTHORIZED</code>，维护另接受 <code>EXPIRED</code>（记录授权期内已实现的内容）。<code>gates.P2.state: passed</code> 本身不再等于授权；hook 找不到 PoMaster 包时判 <code>UNAVAILABLE</code> 并拒绝（仅前端任务）。maintain 侧映射：<code>STALE</code> → <code>MAINTAIN_REBIND_REQUIRED</code>，<code>NOT_AUTHORIZED</code> / <code>RECEIPT_UNBOUND</code> → <code>MAINTAIN_TAKEOVER_REQUIRED</code>。</p>
<p><strong>写时闸覆盖 Bash。</strong>安装器把 <code>frontend-write-gate.py</code> 注册到 <code>Edit|Write|MultiEdit|Bash</code>；<code>.claude/settings.json</code> 缺失时直接创建，旧注册缺 <code>Bash</code> 时补齐，<code>--verify-installed</code> 把未注册报为 <code>unregistered</code>。Bash 命令按写入目标判卷（<code>&gt;</code>、<code>&gt;&gt;</code>、<code>tee</code>、<code>sed -i</code>、<code>cp</code>/<code>mv</code>、<code>Set-Content</code>/<code>Out-File</code>），写 <code>outputs/**</code> 需 P2 <code>AUTHORIZED</code>。判卷器出错时，<code>outputs/**</code> 与受保护源码根 fail-closed，其余仍 fail-open。DEPRECATED 层检查只看真实的 import / export from / require / 动态 import，注释里出现层名不再误拦，相对路径引用不再漏拦。</p>
<p><strong>P2 授权跑统一判卷集合。</strong><code>authorize</code> 经内容闸注册表执行全部 authorize 闸：18 个开发前 cross-check（性能/可观测/安全/i18n/a11y 五个测量闸只在开发后跑）、高风险组件 POC、设计基线确认、设计决策冲突，以及六道 Gate（Existing Truth 判 CONFLICT/UNCERTAIN/EVOLUTION_REQUIRED 即拒；ArchCompliance 查 stack-baseline；NewEntity 另重放已登记 <code>created_via: new_entity_gate</code> 实体的十问证据）。错误带 <code>[gate-id]</code> 前缀；opt-in 闸在其产物缺失时静默；判卷器异常按阻断处理。</p>

<p>除按 lane 划分的阶段门禁外，还有一层<strong>治理内核</strong>横切所有组件：开发前由 Existing Truth Gate 用五态词汇（SATISFIED / GAP / CONFLICT / UNCERTAIN / EVOLUTION_REQUIRED）判定存量是否已满足需求，NO-OP（不改文档直接开发）是一等公民成功结果并持久化 receipt（写入 hook 只对前端自有 outputs——`outputs/frontend/`、前端 handoff——生效，BP 与后端输出不受影响）；变更统一经六道 Gate pipeline（MutationScope → Authority → ExistingTruth → Conflict → NewEntity → ArchCompliance，便宜先查、任一 DENY 即终止）；规则按 L0-L4 分级执行（GOVERNANCE_INVARIANT / CURRENT_BASELINE / DOMAIN_CONTRACT / ENGINEERING_POLICY / TASK_LOCAL，其中 L3/L4 永不阻断写入）；受控变更通过 Permit 家族（Mutation / Deviation / Code Mutation，共享同一公共字段族）与 ACR 演进通道（assumptions + revisit_triggers + Architecture Challenge 上报 + Planned/Implemented/Verified 三方对账 + verify checkpoint）。治理概念总账见 <code>references/governance-concept-ledger.yaml</code>。</p>

<p>在文档交叉校验层，registry 引用完整性门禁（validate_frontend_delivery）拦截臆造数据写入事实源：field-semantic-registry 的 <code>API_REQ.*</code> 字段 id 前缀必须解析到 api-requirement-registry 已登记 requirement；data-model-registry 的 <code>source_requirement_id</code> / <code>source_model_id</code> 必须解析到已登记 requirement / model（或 <code>SPEC.*</code> 章节引用）；component-selection-register 的 <code>component_demand</code> 禁止重复条目、未登记 component_ref 与实现名冒用；蓝图 slot 必须登记在模板 <code>slot_order</code> 中。</p>

---

## 输出文档体系

PoMaster 把所有可验证事实写成机器 source（JSON-formed YAML），Markdown 只是这些 source 的确定性编译视图，没有独立权威。输出按职责分层：

| 层 | 目录 | 含义 |
| --- | --- | --- |
| 输入 | `00_input/` | 不可变基线（蓝图、决策 delta） |
| 计划 | `10_planned/` | 开发前机器事实，编译器 derive + scaffold 产出，门禁对 `TODO` fail-closed |
| 验证 | `20_verified/` | 开发后仓库证据，只能来自扫描 / 代码哈希 |
| 生成 | `30_generated/` | 确定性编译 Markdown |
| 交接 | `outputs/handoffs/` | 跨角色能力 / 接口交接 |
| 指南 | `.trellis/spec/guides/` | 活体手册（`authority: canonical`） |

前端计划层（`outputs/frontend/10_planned/`）包含完整的页面组合治理：六层全局 registry（Application Shell / Page Template / Page Anatomy / Action Placement / Navigation Transition）+ 逐页 Screen Blueprint + API 需求登记 + 组件 / 模式 / 样式归属登记 + 依赖登记 + 错误映射 / Mock 契约 / 格式化器登记。在此基础上叠加三层 **opt-in 逐页治理**：原型双层提取（`prototype-ux-content-spec` + `prototype-visual-spec`，仅 `prototype-derived` 基线启用）、交互契约（`interaction-contract-registry`，手势->动作->接口）、页面级 spec（`page-readiness-registry` + `30_generated/page-specs/<page-id>.md` 编译视图，`PAGE_SPEC_READY`）。前端->后端 contract 通过 `api_requirement_traceability` 追溯 ACCEPTED 需求；维护回执通过 `post_development_output` 携带 11 项开发后清单。

完整的输出文档总目录（每份文档的路径 / document_type / 用途 / 结构）见：

```text
outputs/what-skill-will-output/README.md
```

前端 artifact registry 由 `contract-index.json` 与 `document-contracts.json` 闭包，并通过 `components.lock.yaml` 解析唯一 owner；当前精确登记 `104` 个前端 document type 与 `108` 个 machine path（其中包含 frontend-to-backend handoff）。其余 BP、后端、guide、其他 handoff 与 role invocation 由 manifest active roots 纳入统一索引扫描，不伪装成 frontend contract-index 条目。注意：这些是 schema 注册口径的结构计数，不是强制口径——schema 注册、实际产出、机器门禁强制是三个有意的嵌套子集（注册最宽、强制最窄），强制集合见各 lane 协议与 planner-gate，不要把注册数读作全量强制。

---

## 后端治理

后端 provider 发布被逐字节锁定到 `README.md`、`SKILL.md`、`assets/**` 和 `scripts/inject.py`。消费端安装范围更窄：只有 `assets/universal/**` 和 `assets/stacks/**` 会被安装到 `.trellis/spec/backend/**` 下。

先预览治理安装。预先存在的未管理 `.trellis/spec/backend/**` 树是迁移阻塞项；项目知识应放在 `.trellis/spec/guides/**`，任务事实应放在 outputs 或 handoffs 中。

后端生命周期只产出两份面向人的手册：

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

前端提案评审保持 receiver-only，只写入 `outputs/handoffs/backend-to-frontend/**`。

---

## 使用流程

### SOP 工作流（从左到右）

下图是前端交付的完整 SOP 工作流：BP 蓝图进入 prepare lane，经一系列编译器派生计划事实源，过 P0/P1/P2 门禁后授权实现，再进 maintain lane 扫描/核对/收尾。**opt-in 门禁**（原型提取 / 交互契约 / 页面级 spec）仅在项目显式启用时 fail-closed，不回溯阻断既有项目。交付校验器（`validate_frontend_delivery.py`）对 opt-in 治理层另设**非阻断可见性通道**：按 lifecycle phase 如实在 `warnings` 里上报「当前阶段应采纳但未采纳」的治理层（不影响 fail/pass 退出码、不可被调用方关闭），让交付时能看出实际采纳了哪些 opt-in 层。

```mermaid
flowchart LR
  classDef bp fill:#e8f0fe,stroke:#1a73e8,color:#000
  classDef opt fill:#fef7e0,stroke:#f9ab00,color:#000
  classDef gate fill:#fce8e6,stroke:#d93025,color:#000
  classDef fin fill:#e6f4ea,stroke:#188038,color:#000

  BP["BP 蓝图<br/>00_input/blueprint-baseline.yaml"]:::bp

  subgraph PREP["Prepare lane · N3 · compile_frontend_*"]
    direction TB
    C1["product-engineering<br/>01-09 计划模型"]
    C2["uiux-functional-spec<br/>08 功能规格（18 页面字段）"]
    C3["page-composition<br/>6 全局 registry + screen-blueprints/&lt;page-id&gt;.yaml"]
    C4["governance-factsources<br/>component/pattern/style/state/vendor/dependency"]
    C5["api-requirements<br/>api-requirement-registry"]
    C6["prototype-extraction<br/>opt-in · prototype-derived"]:::opt
    C7["interaction-contracts<br/>opt-in · 文件存在"]:::opt
    C8["page-spec<br/>opt-in · page-readiness + MD 视图"]:::opt
    C9["preimplementation<br/>FRONTEND-IMPLEMENTATION-BRIEF.md"]
    C1 --> C2 --> C3 --> C4 --> C5 --> C6 --> C7 --> C8 --> C9
  end

  subgraph GATES["门禁 · fail-closed"]
    direction TB
    P0["P0 BP 有效"]
    P1["P1 计划就绪<br/>10 维 readiness"]
    P2["P2 实施授权<br/>11 个 collector"]
    P0 --> P1 --> P2
  end

  CODE["P3 实现<br/>授权范围内代码 + 测试"]:::gate

  subgraph MAINT["Maintain lane · N6"]
    direction TB
    M1["scan 实现证据"]
    M2["reconcile 候选为 verified"]
    M3["ui-content-truth map"]
    M4["P4 后端 handoff 同步"]
    M5["P5 编译 Anatomy"]
    M6["P6 发布证据"]
    M7["P7 收尾回执"]
    M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7
  end

  FIN["N8 收尾<br/>update-spec → commit → finish-work"]:::fin

  BP --> PREP
  PREP --> P0
  P2 --> CODE
  CODE --> MAINT
  MAINT --> FIN
```

### Agent 交互序列

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Main as Main agent
  participant Router as scripts/router.py
  participant Skill as Loaded skill
  participant Trellis as Trellis task/spec
  participant Outputs as outputs/** / handoffs/**

  User->>Main: Describe intent or task delta
  Main->>Router: Optional intent routing
  Router-->>Main: SOP node + candidate skill + manual_invoke_only
  Main->>User: Confirm selected route when execution would run a sub-skill script
  Main->>Skill: Read role/core SKILL.md completely
  Skill->>Trellis: Read scoped specs, task context, adapters
  Skill->>Outputs: Write only declared owner roots
  Skill-->>Main: Receipt, blockers, changed_outputs
  Main->>Trellis: update-spec when durable knowledge changed
  Main->>Trellis: commit, then finish-work
```

实际流程：

```text
intent
-> router recommendation
-> read the owning component SKILL.md
-> apply the adapter/reference contracts
-> run dry-run-first tooling when available
-> write only owned outputs
-> aggregate receipts
-> trellis-update-spec
-> commit
-> trellis-finish-work
```

---

## 仓库目录

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── agents/
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

核心脚本：

- `scripts/pomaster.py` - 统一的 dry-run-first 准备 / 维护 / 收尾 / 状态 / 恢复 / 检查入口；`check` 始终先展示完整目录，只有 `--confirm check --select ...` 才执行显式选中项。
- `scripts/code_check.py` - 统一检查注册、只读发现、副作用门禁、执行适配与结果归一化；其中 `document-governance` 只在可信 PoMaster baseline identity 下检查已安装 spec 的 catalog/身份/固定章节和 exact-normalized 规范重复，并只校验结构化 `authority_ref` / `source_of_truth` / `generated_from`，不猜测普通正文。工作区副作用检查还要求 `--allow-local-write`，外部检查在 MVP 中不执行。
- `scripts/governance_sync.py` - 前端/后端 writable spec 的非破坏性 seed；默认只补缺文件，显式 refresh 才覆盖 provider 文件。
- `scripts/install_spec_enforcement.py` - 在消费项目中安装 SessionStart `<spec-tldr>` / `<spec-bound>` 以及 `task.py bind-spec` 支持。
- `scripts/verify_directory_lock.py` - 验证受控包结构与组件锁定。
- `scripts/validate_output_ownership.py` - 防止组件写入声明之外的输出根目录。
- `scripts/audit_spec_intrusion.py` - 审计 `.trellis/spec/**` 中的 AI 注入非 spec 内容。
- `scripts/publish_skill.py` - 将权威包发布到 `.agents/skills/pomaster`。
- `scripts/sync_component.py` - 分段、对比并事务性替换锁定的 vendored 组件区域。
- `scripts/hash_component_tree.py` - 计算逐字节精确的文件与树 SHA-256 锁定。
- `scripts/aggregate_maintenance_receipts.py` - 验证并汇总组件维护回执。
- `scripts/router.py` - 从目录推荐 SOP 节点与技能；从不自动调用。
- `scripts/pomaster_transaction.py` - 为 PoMaster 拥有的输出提供耐久的项目本地事务支持。
- `scripts/legal_advance.py` - 合法推进契约的唯一实现（纯函数库）：三分类判卷、ADVANCE 段、按路径剥离的语义指纹、退役台账。
- `scripts/content_rejudge.py` - 内容闸注册表引擎（lane 无关）：按变更路径/ID 选闸、全量运行不短路、扫描类闸只拦差量文件内的违规（其余计 inherited），产出 ADVANCE `rejudge`。前端闸表见 `components/what-frontend-coding-should-do/scripts/frontend_gate_registry.py`。
- `scripts/check_test_ratchet.py` - 测试棘轮：读 pytest JUnit 报告，通过数低于 `tests/ratchet.json` 下限即失败。
- `scripts/compile_indexes.py` - 编译 Index of Indexes + Task Context Manifest。
- `scripts/evaluate_semantic_completeness.py` - 跨 lane 语义完整度评估器。
- `components/what-frontend-coding-should-do/scripts/run_gate_pipeline.py` - 六道 Gate pipeline 统一入口（便宜先查、任一 DENY 即终止）。
- `components/what-frontend-coding-should-do/scripts/evaluate_new_entity.py` - 通用实体注册 Gate（entity-registry 按维度 fail-closed）。
- `components/what-frontend-coding-should-do/scripts/evaluate_existing_truth.py` - Existing Truth Gate 五态判定编译器（含 Mutation Permit 投影与写阻断联动）。
- `components/what-frontend-coding-should-do/scripts/analyze_change_localization.py` - Change Localization Chain（Requirement 到 Governed Code Unit 再到文件投影的定位链，派生 Code Mutation Permit）。
- `components/what-frontend-coding-should-do/scripts/reconcile_prototype_denominators.py` - 原型分母对账（DOM 特征计数 vs surfaces/form/grid 登记，不等即 blocker）。
- `components/what-frontend-coding-should-do/scripts/scan_prototype_style_leakage.py` - Style-Blind 泄漏扫描（advisory 默认，可 opt-in 升级 fail_closed）。
- `scripts/maintain_decision.py` - 维护决策分类与 F14 决策投影（`outputs/audit/maintain-decision.yaml`）；纯库，不能直接运行（由 `pomaster.py` 调用）。
- `scripts/cli_common.py` - 命令行公共约定：所有入口的 `main()` 第一句调用 `configure_utf8_console()`，GBK / ASCII 控制台下中文帮助、原因与 JSON 不再乱码或报 `UnicodeEncodeError`；仍建议设置 `PYTHONUTF8=1`。
- `scripts/arch_challenge.py` - Architecture Challenge 上报（复用维护事件链，零写入意图）。
- `scripts/reconcile_three_way.py` - Planned / Implemented / Verified 三方对账。
- `scripts/verify_maintenance_chain.py` - 维护事件链 checkpoint 锚定与增量验证。
- `scripts/validate_granularity_tower.py` - 七级粒度塔校验（`references/granularity-tower.yaml`）。
- `components/what-architect-should-do/scripts/manage_acr.py` - ACR 台账与 Deviation Permit 管理。
- `components/what-backend-coding-should-do/scripts/compile_backend_verified_artifacts.py` - 从 planned 文件派生 verified 脚手架。
- `components/what-backend-coding-should-do/scripts/evaluate_backend_gates.py` - B0–B7 门禁评估器。

<!-- POMASTER-CONTRACT-SNAPSHOT:START -->
- structure_version: `23`
- fixed_components: `9` (`5` core + `4` role)
- role_subskills: `9`
- lifecycle_lanes: `5` (`frontend`, `backend`, `architect`, `designer`, `documenter`)
- frontend_protocols: `45`
- backend_protocols: `32`; backend_stack_overlays: `14`
- frontend_document_types: `105`; frontend_machine_paths: `109`
<!-- POMASTER-CONTRACT-SNAPSHOT:END -->

---

## 本地开发环境安装

使用 Python 3.11+ 并安装固定的运行时依赖：

```bash
python -m pip install -r requirements.txt
```

在 Windows 上的 Codex Desktop 中，若可用也可以使用捆绑的 Python 运行时。

---

## 验证

从 `pomaster/` 仓库根目录运行包检查：

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

期望行为：

- 目录与所有权检查返回 `ok: true`；`manifests/directory-lock.txt` 必须与 `components.lock.yaml` 的 `structure.controlled_children` 渲染结果逐字节一致（改受控目录后运行 `python scripts/verify_directory_lock.py --render --confirm` 重渲文本并同步 `canonical_tree_sha256`，不要手写）；
- 测试通过，当 Windows symlink/junction 权限不可用时允许平台特定跳过；
- 在 `publish_skill.py --confirm` 之后，发布验证报告源与目标树哈希一致。

---

## 发布到 Codex/Trellis 工作区

权威来源是这里的 `pomaster/` 包。生成的发现副本位于：

```text
.agents/skills/pomaster/
```

发布命令：

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

不要直接编辑 `.agents/skills/pomaster/`。

---

## 使用技能

当 Trellis 任务涉及 BP 材料、产品交付知识、前端规划、前端实现维护、frontend-hard-spec 治理、后端生命周期工作或前端到后端 handoff 契约时，调用 PoMaster。

典型收尾：

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

如需结构回滚，先恢复所有活跃事务，保留 receiver-lane 字节，只从已验证的迁移归档恢复旧后端指南，并一次性恢复包清单/树/provider 占位符。详见 `references/upgrade-and-rollback.md`。

---

## 路线图

| Phase | 主题 | 状态 |
| --- | --- | --- |
| Phase 0 | 成熟度元数据与诚实 README | ✅ DONE |
| Phase 1 | 组件治理体系 | ✅ DONE |
| Phase 2 | 前端基础层治理 | ✅ DONE |
| Phase 3 | 页面模板与六层组合治理 | ✅ DONE |
| Phase 4 | 状态分类与数据模型治理 | ✅ DONE |
| Phase 5 | API 契约、HTTP Client 与错误映射 | ✅ DONE |
| Phase 6 | 18 项开发准备度与 AI 禁止行为清单 | ✅ DONE |
| Phase 7 | Index of Indexes + Task Context Manifest | ✅ DONE |
| Phase 8 | 后端最小可行治理骨架 | ✅ DONE |
| Phase 9 | 后端编译器与语义门禁 | ✅ DONE |
| Phase 10 | 架构/设计/文档 Lane 与语义完整度门禁 | ✅ DONE |
| Phase 11 | 治理内核演进（五态判定 · 规则分级 · Permit 家族 · 六道 Gate · ACR · 七级粒度塔 · Change Localization · Style-Blind） | ✅ DONE |

---

## 设计说明

PoMaster 把 FSD、BFF、REST 和 GraphQL 视为不同架构层的概念。它不假设每个前端项目都应该使用“FSD + 逻辑 BFF + REST/GraphQL 混合演进”。每个项目声明自己的实际边界，PoMaster 依据该声明边界验证证据。

---

<h1 id="english-docs">📘 PoMaster English Documentation</h1>

<div align="center">

<p>
  <a href="#中文文档">🇨🇳 切换到中文</a>
</p>

</div>

## Table of Contents

- [Quick Start](#quick-start)
- [Overview](#overview)
- [Core Concepts](#core-concepts-1)
- [What PoMaster Does](#what-pomaster-does)
- [Current Maturity Snapshot](#current-maturity-snapshot)
- [Capability Topology](#capability-topology)
- [Gate Matrix](#gate-matrix)
- [Output Document System](#output-document-system)
- [Backend Governance](#backend-governance)
- [Usage Workflow](#usage-workflow)
- [Repository Layout](#repository-layout)
- [Installation for Local Development](#installation-for-local-development)
- [Validation](#validation)
- [Publishing into a Codex/Trellis Workspace](#publishing-into-a-codextrellis-workspace)
- [Using the Skill](#using-the-skill)
- [Roadmap](#roadmap)
- [Design Note](#design-note)

---

## Quick Start

```bash
# 1. Install dependencies
python -m pip install -r requirements.txt

# 2. Verify package structure and locks
python scripts/verify_directory_lock.py
python scripts/validate_output_ownership.py

# 3. Run the full suite and check the test ratchet (passed counts may only go up; see tests/ratchet.json)
python -m pytest tests -q -p no:cacheprovider --junitxml .pytest_cache/pomaster-junit.xml
python scripts/check_test_ratchet.py --junitxml .pytest_cache/pomaster-junit.xml

# 4. Check current project status
python scripts/pomaster.py --project-root . --lane frontend status
python scripts/pomaster.py --project-root . --lane backend status
python scripts/pomaster.py --project-root . semantic-completeness
```

<blockquote>
💡 <strong>Tip</strong>: All mutating commands default to dry-run; you must explicitly add <kbd>--confirm</kbd> to actually write anything.
</blockquote>

---

## Overview

PoMaster is an enterprise product-delivery skill package for Codex and Trellis. It is not a frontend framework, a backend framework, or a Trellis replacement. It is a strict SOP orchestration layer that keeps business truth, frontend delivery evidence, backend contract responses, quality gates, and closeout receipts in separate accountable Markdown / YAML / JSON lanes.

Its center of gravity is deliberately modest: agent behavior is driven by readable, replayable, publishable, and verifiable SOP contracts instead of remembered best practices.

### Why PoMaster?

| Problem | PoMaster's Approach |
| --- | --- |
| AI oversteps business boundaries | BP owns business truth; technologists derive, never rewrite |
| Frontend-backend contracts live in chat logs | frontend-backend-contract is a deterministic, hashed artifact |
| Custom components appear unchecked | Component / Pattern / Vendor Adapter registries fail-closed |
| State, API, and error handling lack conventions | State machines, API requirements, and error mappings are governed facts |
| Delivery evidence is scattered | Outputs are layered as `00_input / 10_planned / 20_verified / 30_generated / handoffs` |

---

## Core Concepts

### 1. SOP Orchestration, Not a Framework

PoMaster does not generate business code or replace Trellis task flow. It defines who, at which node, under which contract, produces what evidence—and treats missing evidence as a blocker.

### 2. Evidence Layers

| Layer | Directory | Authority Source | Promotion Path |
| --- | --- | --- | --- |
| Input | `00_input/` | BP blueprint, decision deltas | Human confirmation |
| Planned | `10_planned/` | Compiler derive + scaffold | Human completion |
| Verified | `20_verified/` | Code scans / test reports / runtime evidence | Machine evidence |
| Generated | `30_generated/` | Deterministic compilation | Never hand-edited |
| Handoffs | `outputs/handoffs/` | Cross-role negotiation | Mutual receipts |

### 3. Fail-closed

Any `TODO`, missing registry, stale hash, unconfirmed contract, or `verified` claim without bound original evidence blocks the corresponding gate instead of being silently ignored.

**Judge content, not hashes.** Hash equality is a transport check, not a content verdict. Maintenance first compares the verified facts on disk with the previous event (in the fingerprint versions that event declared), then judges the change inside the event: a provenance-only change (new HEAD, new task) is a `provenance-advance`; a real facts change becomes an `evidence-advance` only with `--frontend-verification-evidence`, an explicit `--actor` and `--reason`, and a passing fixed content re-judgement, recorded in the immutable event's `advance` section (evidence digest, old/new anchors, affected IDs, re-judgement). Missing records are retired explicitly through the evidence `retirements[]`. Anything unexplained fails closed with a `reason_code` (`BOUNDARY_UNEXPLAINED` / `TAMPER_SUSPECTED` / `ADVANCE_EVIDENCE_REQUIRED` / `TAKEOVER_CANNOT_ADVANCE` …), the affected IDs, and copy-pasteable recovery commands.

### 4. Ownership Boundaries

- **BP** owns business truth.
- **Frontend** owns technical derivation, implementation evidence, UI/content truth, and Anatomy.
- **Backend** has four authority classes: BP facts, `.trellis/spec/backend/**` code-spec baseline, `outputs/backend/**` plus handoff machine evidence, and `.trellis/spec/guides/**` project guides / architecture / backend living manuals.
- **Backend/API owners** confirm or reject frontend contract baselines through explicit receiver responses.
- **Trellis** remains the task workflow authority.

---

## What PoMaster Does

PoMaster coordinates nine fixed components: five core components with delivery authority, plus four role components that mount SOP-node-scoped sub-skill catalogs without owning any `outputs/**` roots.

<table>
  <thead>
    <tr>
      <th>Component</th>
      <th>Status</th>
      <th>Maturity</th>
      <th>Responsibility</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><code>what-bp-should-do</code></td>
      <td>active (package-internal authority fork)</td>
      <td><strong>HARDENED</strong></td>
      <td>Normalizes interviews, notes, policies, drafts, and samples into a traceable BP blueprint.</td>
    </tr>
    <tr>
      <td><code>frontend-hard-spec</code></td>
      <td>vendored</td>
      <td><strong>MATURE</strong></td>
      <td>Installs universal frontend engineering protocols into Trellis specs.</td>
    </tr>
    <tr>
      <td><code>what-frontend-coding-should-do</code></td>
      <td>active</td>
      <td><strong>OPERATIONAL</strong></td>
      <td>Prepares frontend delivery plans (six-layer page-composition governance + API requirement registry), maintains post-development Anatomy, scans implementation evidence, and coordinates backend handoffs.</td>
    </tr>
    <tr>
      <td><code>what-backend-coding-should-do</code></td>
      <td>active</td>
      <td><strong>FOUNDATIONAL</strong></td>
      <td>Prepares, maintains, and closes out backend implementation guides while preserving isolated frontend-contract receiver mode; B0–B7 gates are executable.</td>
    </tr>
    <tr>
      <td><code>backend-hard-spec</code></td>
      <td>vendored</td>
      <td>SCAFFOLDED</td>
      <td>Installs and verifies the locked universal backend governance baseline.</td>
    </tr>
    <tr>
      <td><code>what-architect-should-do</code></td>
      <td>role</td>
      <td>SCAFFOLDED</td>
      <td>Architecture selection, repository-structure review, and technical assessment; mounts <code>check-project-structure</code>, <code>foundation-governance</code>, <code>frontend-planner</code>, <code>architecture-advisor</code>, <code>entropy-audit</code>.</td>
    </tr>
    <tr>
      <td><code>what-tester-should-do</code></td>
      <td>role</td>
      <td>FOUNDATIONAL</td>
      <td>Quality gates, test planning, spec replay, and debug SOP.</td>
    </tr>
    <tr>
      <td><code>what-designer-should-do</code></td>
      <td>role</td>
      <td>SCAFFOLDED</td>
      <td>Visual design and handoff; mounts <code>visual-design-execution-pack</code> (prototype -> surface-layer extraction SOP, validation owned by the frontend component), no <code>outputs/**</code> write authority.</td>
    </tr>
    <tr>
      <td><code>what-documenter-should-do</code></td>
      <td>role skeleton</td>
      <td>NOT_STARTED</td>
      <td>Documentation and deliverables; PR-1 skeleton with an empty <code>skills/</code> directory.</td>
    </tr>
  </tbody>
</table>

<p><code>Status</code> (vendored / active / role / role skeleton) only signals whether a component is mounted and routable; <code>Maturity</code> signals how deep its content runs. The two are orthogonal: a vendored component may be SCAFFOLDED (backend-hard-spec) or MATURE (frontend-hard-spec), and an active component may be NOT_STARTED (documenter) or OPERATIONAL (frontend-coding). Maturity levels are defined in the <code>maturity</code> field of <code>manifests/components.lock.yaml</code> and enforced by <code>tests/contracts/test_maturity_model.py</code>.</p>

---

## Current Maturity Snapshot

The 7-level maturity model is orthogonal to `package_status` and recorded in the `maturity` field of `manifests/components.lock.yaml`:

| Level | Meaning |
| --- | --- |
| NOT_STARTED | Only planning or skeleton, no formal content |
| SCAFFOLDED | Directory, templates, schema, and entry exist |
| FOUNDATIONAL | Basic rules and a minimal flow exist |
| PARTIAL | Some scenarios run end-to-end |
| OPERATIONAL | Core flow runs on real tasks |
| HARDENED | Validated on real projects with exceptions/drift handled |
| MATURE | Stable, complete, and evolvable |

Current snapshot (2026-08-27):

- **Deep**: BP blueprint compilation (HARDENED), frontend Hard Spec (MATURE), frontend delivery lifecycle (OPERATIONAL).
- **Skeleton and FOUNDATIONAL**: backend lifecycle (B0–B7 gates + verified artifacts compiler), tester role.
- **First sub-skill mounted (SCAFFOLDED)**: visual design role (`visual-design-execution-pack`, validation owned by the frontend component).
- **Not started**: documenter role (NOT_STARTED).
- **Governance kernel evolution delivered (2026-08-23 through 2026-08-27, 11 PRs)**: five-state verdicts with NO-OP receipts, L0-L4 rule tiers, the Permit family, the six-gate pipeline, generic entity gates, the maintain decision projection, ACR and Deviation Permits, Architecture Challenge with three-way reconciliation and checkpoints, the seven-level granularity tower with the Change Localization Chain, Evidence Level with semantic roles, and Style-Blind leakage scanning (see Roadmap Phase 11 and `references/governance-concept-ledger.yaml`).

The backend lane has lifecycle, templates, a receiver, and semantic gates, but its core content must not be treated as peer-mature with the frontend until a real backend project is built on it.

---

## Capability Topology

```mermaid
flowchart LR
  U["User intent / task delta"] --> R["router.py<br/>recommend only,<br/>never auto-invoke"]

  R --> N0["N0 repo / requirement audit"]
  R --> N1["N1 BP blueprint"]
  R --> N2["N2 visual handoff"]
  R --> N3["N3 frontend prepare"]
  R --> N4["N4 implementation / backend lifecycle"]
  R --> N5["N5 quality and testing"]
  R --> N6["N6 frontend maintain / backend receiver"]
  R --> N7["N7 docs and deliverables"]
  R --> N8["N8 closeout"]
  R --> XDBG["X-DBG debug"]

  N1 --> BP["what-bp-should-do<br/>outputs/bp/**"]
  N3 --> FH["frontend-hard-spec<br/>.trellis/spec/frontend/**"]
  N3 --> FE["what-frontend-coding-should-do<br/>outputs/frontend/**"]
  N4 --> BH["backend-hard-spec<br/>.trellis/spec/backend/**"]
  N4 --> BE["what-backend-coding-should-do<br/>outputs/backend/**"]
  N6 --> FE
  N6 --> BR["backend receiver-only<br/>outputs/handoffs/backend-to-frontend/**"]
  N0 --> AR["what-architect-should-do<br/>check-project-structure / entropy-audit"]
  N5 --> QA["what-tester-should-do<br/>quality gate / replay / debug"]
  XDBG --> QA
  N2 --> DS["what-designer-should-do<br/>visual-design-execution-pack<br/>(no outputs write authority)"]
  N7 --> DOC["what-documenter-should-do<br/>role catalog, no outputs root"]
  N8 --> TR["Trellis closeout<br/>update-spec / commit / finish-work"]

  BP --> FE
  FE --> BR
  BR --> FE
  BE --> TR
  QA --> TR
```

---

## Gate Matrix

PoMaster fails closed when evidence is ambiguous or stale. Gates are split into frontend P0–P7, backend B0–B7, and cross-lane semantic completeness.

<table>
  <thead>
    <tr>
      <th>Gate</th>
      <th>Name</th>
      <th>Core Requirement</th>
      <th>Lane</th>
    </tr>
  </thead>
  <tbody>
    <tr><td>P0</td><td>Business baseline valid</td><td>BP blueprint / delta confirmed</td><td>Frontend</td></tr>
    <tr><td>P1</td><td>Tech assessment & UI/UX ready</td><td>Tech assessment, UI content, page-composition registries complete</td><td>Frontend</td></tr>
    <tr><td>P2</td><td>Implementation authorized</td><td>Hard-spec injected, backend proposal confirmed; the P2 receipt is bound, current against confirmation/matrix, and unexpired (shared verdict <code>p2_authorization_verdict</code>)</td><td>Frontend</td></tr>
    <tr><td>P3</td><td>Frontend implementation complete</td><td>Authorized code and tests complete</td><td>Frontend</td></tr>
    <tr><td>P4</td><td>Backend contract synced</td><td>Backend handoff matches actual calls</td><td>Frontend</td></tr>
    <tr><td>P5</td><td>Verified sidecars & Anatomy current</td><td>20_verified sidecars + Anatomy match current review range</td><td>Frontend</td></tr>
    <tr><td>P6</td><td>Release evidence</td><td>Integration / release / rollback evidence present</td><td>Frontend</td></tr>
    <tr><td>P7</td><td>Documentation closeout</td><td>Anatomy, receipt, maintenance checklist current</td><td>Frontend</td></tr>
    <tr><td>B0</td><td>Business baseline valid</td><td>BP baseline / delta valid; the declared BP SHA is judged along the BP publish event chain: current passes, on the chain with no consumed BP ID passes (provenance-advance advisory), consumed IDs block with the affected IDs listed (coarse mode), off the chain blocks (undecidable)</td><td>Backend</td></tr>
    <tr><td>B1</td><td>Backend plan ready</td><td>Architecture, tech baseline, API, DB, transaction, security, test, release plans exist</td><td>Backend</td></tr>
    <tr><td>B2</td><td>Implementation authorized</td><td>Task scope, hard-spec, API proposal, P0 architecture decisions confirmed</td><td>Backend</td></tr>
    <tr><td>B3</td><td>Backend code complete</td><td>code-anatomy + architecture-implementation-map verified; every conclusion is exactly matched or drifted (the template literal matched/drifted is rejected)</td><td>Backend</td></tr>
    <tr><td>B4</td><td>API contract verified</td><td>api-implementation-map references contract plan and binds api-contract evidence; each row's controller coordinate exists and contains the route literal, and every planned operation has a row</td><td>Backend</td></tr>
    <tr><td>B5</td><td>Data migration verified</td><td>database-implementation-map references schema plan and binds migration-schema evidence; cited migration files exist</td><td>Backend</td></tr>
    <tr><td>B6</td><td>Runtime & release verified</td><td>runtime-deployment-map + test-evidence verified; cited test files exist and contain the named cases</td><td>Backend</td></tr>
    <tr><td>B7</td><td>Documentation closeout</td><td>drift-register has no open high-risk drift, Anatomy current</td><td>Backend</td></tr>
    <tr><td>SC</td><td>Semantic completeness</td><td>Frontend/backend BP hash aligned, backend response confirmed, P7/B7 passed</td><td>Cross-lane</td></tr>
  </tbody>
</table>

<p><strong>P2 has exactly one verdict.</strong> The write hook (<code>frontend-write-gate.py</code>), the <code>task.py start</code> planner gate, the subagent gate, and root <code>maintain</code> all call <code>delivery_truth_contract.p2_authorization_verdict</code>, which returns one of <code>AUTHORIZED / NOT_AUTHORIZED / RECEIPT_UNBOUND / STALE / EXPIRED / TASK_MISMATCH / UNAVAILABLE</code>. Consumers differ only through the explicit <code>P2_VERDICT_POLICY</code>: writes accept <code>AUTHORIZED</code>; maintenance also accepts <code>EXPIRED</code> (it records what was implemented under the authorization). <code>gates.P2.state: passed</code> alone is no longer authorization, and a hook that cannot locate the PoMaster package returns <code>UNAVAILABLE</code> and refuses (frontend tasks only). Maintain maps <code>STALE</code> to <code>MAINTAIN_REBIND_REQUIRED</code> and <code>NOT_AUTHORIZED</code> / <code>RECEIPT_UNBOUND</code> to <code>MAINTAIN_TAKEOVER_REQUIRED</code>.</p>
<p><strong>The write gate covers Bash.</strong> The installer registers <code>frontend-write-gate.py</code> on <code>Edit|Write|MultiEdit|Bash</code>; a missing <code>.claude/settings.json</code> is created and an older registration lacking <code>Bash</code> is upgraded, and <code>--verify-installed</code> reports a missing registration as <code>unregistered</code>. Bash commands are judged by their write targets (<code>&gt;</code>, <code>&gt;&gt;</code>, <code>tee</code>, <code>sed -i</code>, <code>cp</code>/<code>mv</code>, <code>Set-Content</code>/<code>Out-File</code>); writing <code>outputs/**</code> needs P2 <code>AUTHORIZED</code>. When a judge errors, <code>outputs/**</code> and protected source roots fail closed; everything else stays fail-open. The DEPRECATED-layer check reads real import / export-from / require / dynamic-import specifiers, so a layer name in a comment no longer blocks and a relative-path import no longer slips through.</p>
<p><strong>P2 authorization runs one unified gate set.</strong> <code>authorize</code> executes every authorize gate of the content gate registry: the 18 pre-development cross-checks (the five measurement gates - performance/observability/security/i18n/a11y - run only after development), high-risk component POC, design-baseline confirmation, design-decision conflicts, and the six-gate pipeline (Existing Truth refuses CONFLICT/UNCERTAIN/EVOLUTION_REQUIRED; ArchCompliance checks the stack baseline; NewEntity also replays the ten-question evidence of rows registered with <code>created_via: new_entity_gate</code>). Errors carry a <code>[gate-id]</code> prefix; opt-in gates stay silent while their artifacts are absent; a crashing gate blocks.</p>

<p>On top of the per-lane phase gates sits a cross-component <strong>governance kernel</strong>: before development, the Existing Truth Gate judges whether existing facts already satisfy the requirement using the five-state vocabulary (SATISFIED / GAP / CONFLICT / UNCERTAIN / EVOLUTION_REQUIRED), and NO-OP (proceed without touching documents) is a first-class success with a persisted receipt (the write hook enforces it only on frontend-owned outputs - `outputs/frontend/` and the frontend handoffs - never on BP or backend outputs). Changes pass one unified six-gate pipeline (MutationScope -&gt; Authority -&gt; ExistingTruth -&gt; Conflict -&gt; NewEntity -&gt; ArchCompliance; cheapest first, any DENY short-circuits). Rules execute through the L0-L4 tier registry (GOVERNANCE_INVARIANT / CURRENT_BASELINE / DOMAIN_CONTRACT / ENGINEERING_POLICY / TASK_LOCAL; L3/L4 never block writes). Controlled changes flow through the Permit family (Mutation / Deviation / Code Mutation, sharing one public field family) and the ACR evolution channel (assumptions + revisit_triggers + Architecture Challenge reporting + Planned/Implemented/Verified three-way reconciliation + verify checkpoints). The concept ledger lives at <code>references/governance-concept-ledger.yaml</code>.</p>

<p>At the cross-document validation layer, registry reference-integrity gates (validate_frontend_delivery) block fabricated data from entering the fact sources: <code>API_REQ.*</code> field ids in field-semantic-registry must resolve to a registered requirement in api-requirement-registry; <code>source_requirement_id</code> / <code>source_model_id</code> in data-model-registry must resolve to a registered requirement / model (or a <code>SPEC.*</code> section reference); <code>component_demand</code> rows in component-selection-register must not duplicate keys, reference unregistered component refs, or misuse implementation names; blueprint slots must be declared in the template's <code>slot_order</code>.</p>

---

## Output Document System

PoMaster writes every verifiable fact as a machine source (JSON-formed YAML); Markdown is only a deterministic compiled view of those sources and has no independent authority. Outputs are layered by responsibility:

| Layer | Directory | Meaning |
| --- | --- | --- |
| Input | `00_input/` | Immutable baseline (blueprint, decision deltas) |
| Planned | `10_planned/` | Pre-development machine facts; compilers derive + scaffold, gates fail closed on `TODO` |
| Verified | `20_verified/` | Post-development repository evidence; only from scans / code hashes |
| Generated | `30_generated/` | Deterministic compiled Markdown |
| Handoffs | `outputs/handoffs/` | Cross-role capability / interface handoff |
| Guides | `.trellis/spec/guides/` | Living manuals (`authority: canonical`) |

The frontend planned layer (`outputs/frontend/10_planned/`) carries the full page-composition governance: six global registries (Application Shell / Page Template / Page Anatomy / Action Placement / Navigation Transition) + per-page Screen Blueprint + API requirement registry + component / pattern / style-ownership registries + dependency registry + error mapping / mock contract / formatter registry. On top of this sit three **opt-in per-page governance layers**: prototype dual extraction (`prototype-ux-content-spec` + `prototype-visual-spec`, active only when the baseline is `prototype-derived`), interaction contracts (`interaction-contract-registry`, gesture -> action -> API), and the page-level spec (`page-readiness-registry` + `30_generated/page-specs/<page-id>.md` compiled view, `PAGE_SPEC_READY`). The frontend-to-backend contract traces ACCEPTED requirements via `api_requirement_traceability`; the maintenance receipt carries the 11-item post-development checklist via `post_development_output`.

The complete output document catalog (path / document_type / purpose / structure for every document) lives at:

```text
outputs/what-skill-will-output/README.md
```

The frontend artifact registry closes `contract-index.json` and `document-contracts.json`, then resolves the unique owner through `components.lock.yaml`; it currently registers exactly `104` frontend document types and `108` machine paths, including the frontend-to-backend handoff rows. Remaining BP, backend, guide, other-handoff, and role-invocation artifacts are discovered from manifest active roots instead of masquerading as frontend registry rows. Note: these are structural schema-registration counts, not enforcement counts — schema registration, actual production, and gate enforcement are three deliberately nested subsets (registration widest, enforcement narrowest); for the enforced set, see the per-lane protocols and the planner gate, and do not read the registration count as blanket enforcement.

---

## Backend Governance

The backend provider publication is byte-locked to `README.md`, `SKILL.md`, `assets/**`, and `scripts/inject.py`. Consumer installation is narrower: only `assets/universal/**` and `assets/stacks/**` are installed under `.trellis/spec/backend/**`.

Preview governance installation first. A pre-existing unmanaged `.trellis/spec/backend/**` tree is a migration blocker; project knowledge belongs in `.trellis/spec/guides/**`, and task facts belong in outputs or handoffs.

Backend lifecycle compiles exactly two human-facing manuals:

- `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md`
- `.trellis/spec/guides/backend/BACKEND-ANATOMY.md`

Frontend-proposal review remains receiver-only and writes only `outputs/handoffs/backend-to-frontend/**`.

---

## Usage Workflow

### SOP workflow (left to right)

The diagram below is the full frontend delivery SOP: the BP blueprint enters the prepare lane, a chain of compilers derives the planned factsources, the P0/P1/P2 gates authorize implementation, then the maintain lane scans / reconciles / closes out. **Opt-in gates** (prototype extraction / interaction contracts / page-level spec) fail-closed only when a project explicitly adopts them; they do not retroactively block existing projects. The delivery validator (`validate_frontend_delivery.py`) additionally exposes a **non-blocking visibility channel** for opt-in governance layers: it truthfully reports in `warnings` the layers that should have been adopted at the current lifecycle phase but were not (without affecting the fail/pass exit code, and cannot be disabled), so delivery can show which opt-in layers were actually adopted.

```mermaid
flowchart LR
  classDef bp fill:#e8f0fe,stroke:#1a73e8,color:#000
  classDef opt fill:#fef7e0,stroke:#f9ab00,color:#000
  classDef gate fill:#fce8e6,stroke:#d93025,color:#000
  classDef fin fill:#e6f4ea,stroke:#188038,color:#000

  BP["BP blueprint<br/>00_input/blueprint-baseline.yaml"]:::bp

  subgraph PREP["Prepare lane · N3 · compile_frontend_*"]
    direction TB
    C1["product-engineering<br/>01-09 planned models"]
    C2["uiux-functional-spec<br/>08 (18 page fields)"]
    C3["page-composition<br/>6 global registries + screen-blueprints/&lt;page-id&gt;.yaml"]
    C4["governance-factsources<br/>component/pattern/style/state/vendor/dependency"]
    C5["api-requirements<br/>api-requirement-registry"]
    C6["prototype-extraction<br/>opt-in · prototype-derived"]:::opt
    C7["interaction-contracts<br/>opt-in · file presence"]:::opt
    C8["page-spec<br/>opt-in · page-readiness + MD view"]:::opt
    C9["preimplementation<br/>FRONTEND-IMPLEMENTATION-BRIEF.md"]
    C1 --> C2 --> C3 --> C4 --> C5 --> C6 --> C7 --> C8 --> C9
  end

  subgraph GATES["Gates · fail-closed"]
    direction TB
    P0["P0 BP valid"]
    P1["P1 plan ready<br/>10-dim readiness"]
    P2["P2 authorize<br/>11 collectors"]
    P0 --> P1 --> P2
  end

  CODE["P3 implement<br/>authorized scope + tests"]:::gate

  subgraph MAINT["Maintain lane · N6"]
    direction TB
    M1["scan implementation"]
    M2["reconcile candidates to verified"]
    M3["ui-content-truth map"]
    M4["P4 backend handoff sync"]
    M5["P5 compile Anatomy"]
    M6["P6 release evidence"]
    M7["P7 closeout receipt"]
    M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7
  end

  FIN["N8 closeout<br/>update-spec -> commit -> finish-work"]:::fin

  BP --> PREP
  PREP --> P0
  P2 --> CODE
  CODE --> MAINT
  MAINT --> FIN
```

### Agent interaction sequence

```mermaid
sequenceDiagram
  autonumber
  actor User
  participant Main as Main agent
  participant Router as scripts/router.py
  participant Skill as Loaded skill
  participant Trellis as Trellis task/spec
  participant Outputs as outputs/** / handoffs/**

  User->>Main: Describe intent or task delta
  Main->>Router: Optional intent routing
  Router-->>Main: SOP node + candidate skill + manual_invoke_only
  Main->>User: Confirm selected route when execution would run a sub-skill script
  Main->>Skill: Read role/core SKILL.md completely
  Skill->>Trellis: Read scoped specs, task context, adapters
  Skill->>Outputs: Write only declared owner roots
  Skill-->>Main: Receipt, blockers, changed_outputs
  Main->>Trellis: update-spec when durable knowledge changed
  Main->>Trellis: commit, then finish-work
```

Practical flow:

```text
intent
-> router recommendation
-> read the owning component SKILL.md
-> apply the adapter/reference contracts
-> run dry-run-first tooling when available
-> write only owned outputs
-> aggregate receipts
-> trellis-update-spec
-> commit
-> trellis-finish-work
```

---

## Repository Layout

```text
pomaster/
├── SKILL.md
├── requirements.txt
├── agents/
├── adapters/
├── components/
├── manifests/
│   └── components.lock.yaml
├── references/
├── scripts/
└── tests/
```

Key scripts:

- `scripts/pomaster.py` - unified dry-run-first prepare / maintain / closeout / status / recover entrypoint, supporting frontend / backend / architect / designer / documenter lanes.
- `scripts/governance_sync.py` - non-destructive frontend/backend writable-spec seeding; normal runs add missing provider files and explicit refresh is the only overwrite path.
- `scripts/install_spec_enforcement.py` - installs SessionStart `<spec-tldr>` / `<spec-bound>` and `task.py bind-spec` support into a consumer project.
- `scripts/verify_directory_lock.py` - validates the controlled package structure and component locks.
- `scripts/validate_output_ownership.py` - prevents components from writing outside declared output roots.
- `scripts/audit_spec_intrusion.py` - audits `.trellis/spec/**` for AI-injected non-spec content.
- `scripts/publish_skill.py` - publishes the authoritative package into `.agents/skills/pomaster`.
- `scripts/sync_component.py` - stages, diffs, and transactionally replaces a locked vendored component zone.
- `scripts/hash_component_tree.py` - computes byte-exact per-file and tree SHA-256 locks.
- `scripts/aggregate_maintenance_receipts.py` - validates and aggregates component maintenance receipts.
- `scripts/router.py` - recommends SOP nodes and skills from the catalog; it never auto-invokes.
- `scripts/pomaster_transaction.py` - durable project-local transaction support for PoMaster-owned outputs.
- `scripts/legal_advance.py` - the single implementation of the legal-advance contract (pure library): three-way classification, the ADVANCE section, path-based semantic fingerprints, the retirement ledger.
- `scripts/content_rejudge.py` - the content gate registry engine (lane-agnostic): selects gates by changed paths/IDs, runs them without short-circuiting, lets scanner gates block only findings inside the changed files (the rest count as `inherited`), and produces the ADVANCE `rejudge`. The frontend gate table is `components/what-frontend-coding-should-do/scripts/frontend_gate_registry.py`.
- `scripts/check_test_ratchet.py` - test ratchet: reads a pytest JUnit report and fails when passed counts drop below `tests/ratchet.json`.
- `scripts/compile_indexes.py` - compiles the Index of Indexes + Task Context Manifest.
- `scripts/evaluate_semantic_completeness.py` - cross-lane semantic completeness evaluator.
- `components/what-frontend-coding-should-do/scripts/run_gate_pipeline.py` - unified six-gate pipeline entrypoint (cheapest first, any DENY short-circuits).
- `components/what-frontend-coding-should-do/scripts/evaluate_new_entity.py` - generic entity-registry gate (fail-closed per dimension).
- `components/what-frontend-coding-should-do/scripts/evaluate_existing_truth.py` - Existing Truth Gate five-state compiler (Mutation Permit projection + write-gate integration).
- `components/what-frontend-coding-should-do/scripts/analyze_change_localization.py` - Change Localization Chain (Requirement to Governed Code Unit to file projection, minting the Code Mutation Permit).
- `components/what-frontend-coding-should-do/scripts/reconcile_prototype_denominators.py` - prototype denominator reconciliation (DOM feature counts vs surfaces/form/grid registrations).
- `components/what-frontend-coding-should-do/scripts/scan_prototype_style_leakage.py` - Style-Blind leakage scanner (advisory by default, opt-in promotion to fail_closed).
- `scripts/maintain_decision.py` - maintenance decision classification and the F14 decision projection (`outputs/audit/maintain-decision.yaml`); a library, not runnable on its own (called by `pomaster.py`).
- `scripts/cli_common.py` - shared CLI conventions: every entry point's `main()` first calls `configure_utf8_console()`, so Chinese help, reasons and JSON survive GBK / ASCII consoles; `PYTHONUTF8=1` is still recommended.
- `scripts/arch_challenge.py` - Architecture Challenge reporting on the maintenance event chain (zero write intent).
- `scripts/reconcile_three_way.py` - Planned / Implemented / Verified three-way reconciliation.
- `scripts/verify_maintenance_chain.py` - event-chain checkpoint anchoring and incremental verification.
- `scripts/validate_granularity_tower.py` - seven-level granularity tower validation (`references/granularity-tower.yaml`).
- `components/what-architect-should-do/scripts/manage_acr.py` - ACR ledger and Deviation Permit management.
- `components/what-backend-coding-should-do/scripts/compile_backend_verified_artifacts.py` - derives verified-artifact scaffolds from planned files.
- `components/what-backend-coding-should-do/scripts/evaluate_backend_gates.py` - B0–B7 gate evaluator.

---

## Installation for Local Development

Use Python 3.11+ and install the pinned runtime dependencies:

```bash
python -m pip install -r requirements.txt
```

On Windows inside Codex Desktop, the bundled Python runtime can also be used when available.

---

## Validation

Run package checks from the `pomaster/` repository root:

```bash
python scripts/verify_directory_lock.py
python scripts/verify_directory_lock.py --check-sources
python scripts/validate_output_ownership.py
python -m unittest discover -s tests -v
python scripts/publish_skill.py --verify-only
```

Expected behavior:

- directory and ownership checks return `ok: true`; `manifests/directory-lock.txt` must equal the rendering of `structure.controlled_children` in `components.lock.yaml` byte-for-byte (after changing controlled directories run `python scripts/verify_directory_lock.py --render --confirm` to re-render the text and its `canonical_tree_sha256`; never hand-edit it);
- tests pass, with platform-specific skips allowed when Windows symlink/junction privileges are unavailable;
- publish verification reports identical source and destination tree hashes after `publish_skill.py --confirm`.

---

## Publishing into a Codex/Trellis Workspace

The authoritative source is this `pomaster/` package. The generated discovery copy lives at:

```text
.agents/skills/pomaster/
```

Publish with:

```bash
python scripts/publish_skill.py --confirm
python scripts/publish_skill.py --verify-only
```

Do not edit `.agents/skills/pomaster/` directly.

---

## Using the Skill

Invoke PoMaster when a Trellis task touches BP material, product delivery knowledge, frontend planning, frontend implementation maintenance, frontend-hard-spec governance, backend lifecycle work, or frontend-to-backend handoff contracts.

Typical closeout:

```text
$pomaster maintain
-> aggregate component receipts
-> trellis-update-spec
-> Trellis Phase 3.4 commit
-> trellis-finish-work
```

For structure rollback, recover any active transaction first, preserve receiver-lane bytes, restore legacy backend guides only from the verified migration archive, and restore the package manifest/tree/provider placeholder as one package revision. See `references/upgrade-and-rollback.md`.

---

## Roadmap

| Phase | Theme | Status |
| --- | --- | --- |
| Phase 0 | Maturity metadata & honest README | ✅ DONE |
| Phase 1 | Component governance system | ✅ DONE |
| Phase 2 | Frontend foundation governance | ✅ DONE |
| Phase 3 | Page templates & six-layer composition | ✅ DONE |
| Phase 4 | State classification & data model governance | ✅ DONE |
| Phase 5 | API contract, HTTP client & error mapping | ✅ DONE |
| Phase 6 | 18 readiness dimensions & AI forbidden rules | ✅ DONE |
| Phase 7 | Index of Indexes + Task Context Manifest | ✅ DONE |
| Phase 8 | Backend minimum viable governance skeleton | ✅ DONE |
| Phase 9 | Backend compiler & semantic gates | ✅ DONE |
| Phase 10 | Architect/Designer/Documenter lanes & semantic completeness | ✅ DONE |
| Phase 11 | Governance kernel evolution (five-state verdicts, rule tiers, permit family, six-gate pipeline, ACR, granularity tower, Change Localization, Style-Blind) | ✅ DONE |

---

## Design Note

PoMaster treats FSD, BFF, REST, and GraphQL as concepts from different architectural layers. It does not assume every frontend project should use "FSD + logical BFF + REST/GraphQL hybrid evolution." Each project declares its actual boundary, and PoMaster verifies evidence against that declared boundary.
