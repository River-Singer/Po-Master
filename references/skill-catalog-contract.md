# Skill 目录公约

`components/<role>/skills/**` 与 `references/skills/**` 是外部 skill 的**只读参考镜像**，服务于 PoMaster 的意图路由（SOP 节点 → skill 推荐）。它们**不是** component，不占 `fixed_component_ids` 名额，不进 `output_ownership` 表。

每个物理 role sub-skill（`components/<role>/skills/<skill>/SKILL.md`）必须在
`skill-index.md` 中恰有一个条目，且 `id`、`path`、`owner_component` 与物理
目录一致；索引中的每个 role-owned path 也必须存在。空 role catalog 保持
显式骨架，不创建虚构条目。

## 三条硬性边界

1. **只读参考，不进治理流水线**
   - sub-skill 目录下的任何 `SKILL.md` / `scripts/` / `templates/` / `references/` 都**不能**通过 `governance_sync.py` 类流程被写入 `.trellis/spec/**`。`governance_sync.py` 只服务于 `frontend-hard-spec` 一个组件。
   - 若某个 skill 内附 `scripts/`，PoMaster **不主动调用**；由主 agent 与用户在推荐阶段显式确认后再执行。`router.py` 输出必带 `execution_hint: manual_invoke_only`。

2. **保持 pomaster 组件契约**
   - v5 起 `fixed_component_ids` 由 5 个 core + N 个 role 组成（当前 role 数为 4：architect / tester / designer / documenter）。`references/component-contract.md` 明文该分层。
   - Sub-skill 归属通过两处双写：
     - 物理位置：`components/<role>/skills/<skill-name>/`
     - 索引字段：`references/skill-index.md` 每条 `owner_component: what-<role>-should-do`
   - `verify_directory_lock.py` 只做 `controlled_children` allowlist 校验；不对 sub-skill 内容做 byte lock（sub-skill 视为可迭代的外部资源，允许 pomaster 侧对其内部路径/输出契约做补丁式修改，不像 vendored core zone 那样字节锁定）。

3. **中文即主语言**
   - 每个 skill 的 `SKILL.md` 内容以**中文**呈现（含中文注释与说明段）。原上游若为英文，pomaster 侧翻译后校验；不再维护并列的 `SKILL.zh.md` 影子文档。
   - Frontmatter 的 `description` 字段保留英文（供平台 auto-trigger 匹配跨语言意图），正文改中文。
   - 触发关键字 (`triggers`)、SOP 节点归属、owner_component 等元数据统一在 `references/skill-index.md` 里维护，SKILL.md 正文只做人类可读描述。

## Skill invocation 输出契约

每个 skill **每次调用**的完整产出必须落到统一根路径：

```
outputs/skill-invocations/<YYYYMMDD-HHMMSS>-<skill-id>/
├─ invocation.json       # 最小 freshness envelope；只有存在且有效时才可标 current
├─ report.md            # 主报告（Markdown，人+机器可读）
├─ summary.html         # 面向人类的最终汇报（HTML 汇总视图）
└─ artifacts/           # 可选：evidence、日志摘录、截图等辅助产出
```

**目录命名**：
- `<YYYYMMDD-HHMMSS>` 采用**本地时间**（与 `quality-architecture-gate` 现有 `create-report-output.mjs` 生成的时间戳格式一致）
- `<skill-id>` 即 `references/skill-index.md` 里的 skill id（如 `check-project-structure`）
- 若同一秒内多次调用（罕见），追加 `-02`、`-03` 后缀避免碰撞

**至少要有的两份文件**：
- `report.md` — **主报告**。承载 skill 的完整判断/结论/数据。人类和其他 agent 都能读。skill 内部可以用不同名（例如 quality-gate 用 `result-check.md`），但**必须存在等价物**。
- `summary.html` — **面向人类的最终汇报**。skill 内部可命名 `final-report.html` 或类似，但**必须以 HTML 形式提供人类可读的总结**。

### Freshness envelope

新 invocation 若要被统一索引标为 `current`，同目录必须有 `invocation.json`，至少包含：

```json
{
  "schema_version": 1,
  "document_type": "role-skill-invocation",
  "skill_id": "<skill-index id>",
  "owner_component": "what-<role>-should-do",
  "task_id": "<exact Trellis task id>",
  "review_range": "<bound review range>",
  "repository_revision": "<bound revision>",
  "generated_at": "<ISO-8601>",
  "authority": "snapshot",
  "result": "passed|blocked|needs_review|not_applicable",
  "source_digest": "<sha256>",
  "artifact_sha256": {"report.md": "<sha256>", "summary.html": "<sha256>"},
  "supersedes": []
}
```

报告文件另有名字的 skill 用可选字段 `artifact_roles` 声明角色映射，例如 quality-architecture-gate：`"artifact_roles": {"report": "result-check.md", "summary": "final-report.html"}`；两个映射文件都必须出现在 `artifact_sha256` 中，否则判 `invalid`。没有 `artifact_roles` 时仍要求 `report.md` 与 `summary.html`。

缺 envelope 的既有目录属于 `legacy/historical`；task 不匹配属于 `historical`，task 匹配但当前 task 未声明 review range 或 repository revision 属于 `unbound`，任一已声明绑定不匹配或 artifact hash 漂移属于 `stale`。只有 task/review/revision 与 artifact hashes 全部匹配才标 `current`。这些非 current 状态都可导航，但不得满足 mandatory gate。该 envelope 是 snapshot 索引，不转移 core artifact 的 authority；当前 Index of Indexes 仅消费它做 freshness 导航，不把 `current` 自动提升为 closeout 授权。

### Task-scoped artifact profile

Trellis `task.json.artifact_profile` 可把本任务文档分为三组：`required`（document type 列表）、`conditional`（`document_type` + `when`）和 `not_applicable`（`document_type` + 非空 `reason` + `evidence_refs`）。三组必须互斥且只引用 contract-index 已知类型；缺 profile 时 Index of Indexes 标 `needs_curation`，不得把全部 planned 文档暗示为同等必需。当前 consumer 是 `INDEX-TASK-CONTEXT.md` 与 `TASK-CONTEXT-MANIFEST.yaml` 的范围投影；它不替代 P/B gate 或 closeout receipt。

**skill 自决内容**：
- 主报告的具体章节结构由 skill 决定
- HTML 汇总的样式与布局由 skill 决定
- artifacts 里放什么由 skill 决定
- 是否额外产出 `planning/`、`evidence/`、`report-data.json` 等辅助文件也由 skill 决定

**pomaster 只约束目录位置与两份必备文件的存在性**，不约束内容格式，让每个 skill 独立管理。

**orchestrator_ownership 声明**：`outputs/skill-invocations/**` 是 orchestrator（pomaster）声明的 active_root（见 `manifests/components.lock.yaml`）。任何 role component 或 sub-skill 都可以往这里写；`what-frontend-coding-should-do` 等 core component 不得侵占。

## skill 归类

新增 skill 时：

1. 按 `sop-node-map.md` 判定归属节点，找到对应 role component（架构类 → architect，测试/调试类 → tester，视觉类 → designer，文档类 → documenter；跨切面且无自然 role owner 的走 X-EXT / X-META / X-REF）。
2. **有 role owner 的情况**：sub-skill 放入 `components/<role>/skills/<skill-name>/`，若原为英文则翻译成中文后放入（不再保留 `.zh.md` 影子文档）。
3. **无 role owner 的情况**（X-EXT / X-META / X-REF）：放入 `references/skills/<X-slug>/<skill-name>/`，同样翻译成中文。
4. 在 skill 的 `SKILL.md` 底部追加"输出契约"段，声明 `outputs/skill-invocations/<t>-<skill-id>/` 下的产出结构。若 skill 有脚本，脚本内的输出路径必须落到该目录。
5. 在 `references/skill-index.md` 追加条目，`path` 用实际物理路径，`owner_component` 用对应 role ID 或 `null`。
6. 更新 `manifests/components.lock.yaml` 的 `controlled_children`：新增 skill 目录的每一级 allowlist。
7. 运行 `python scripts/verify_directory_lock.py --render --confirm`：按 `controlled_children` 重新渲染 `manifests/directory-lock.txt` 并同步 `canonical_tree_sha256`（目录锁文本是渲染产物，不要手写；verify 会逐字节比对渲染结果）。
8. （已并入第 7 步。）
9. 走完 `verify_directory_lock.py` → `publish_skill.py --verify-only` → `--confirm`。

## 去重与共存

同一 SOP 节点内出现能力重叠的 skill 时（例如前端测试 ×3、视觉 handoff ×4），**PR-1 不强制去重**：

- 在 `skill-index.md` 各条目的 `overlaps_with: [id...]` 字段透明标记。
- `router.py` 在推荐时会附带 overlaps 列表，让主 agent 与用户按当前上下文自选。
- 基于真实使用日志（`outputs/.pomaster/router-log/` 未来若引入）在后续 PR 阶段拍板收敛。

## 禁止事项

- 禁止把 skill 提升为 component（除非走结构迁移流程，见 `.trellis/spec/pomaster/structure-migration-policy.md`）。
- 禁止 skill 把产出写到 `outputs/skill-invocations/` 之外的路径（唯一例外：`debug-mode` 的过程日志 `.claude/debug.log` 仍在项目根，因为它是运行时插桩产出）。
- 禁止 skill 内 SKILL.md 缺失"输出契约"段。
- 禁止让 `router.py` 触发 skill 执行或写盘（读 skill-index + stdout JSON 输出为止）。
