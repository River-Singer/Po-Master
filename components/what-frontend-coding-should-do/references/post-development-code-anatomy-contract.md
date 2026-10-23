# 开发后代码解剖维护契约

## 目录

1. 触发与权威
2. 维护来源
3. 扫描与证据提升
4. Verified sidecar 契约
5. Anatomy 编译门禁
6. 存量项目 adoption
7. 幂等、原子性与失败处理
8. Lifecycle lane receipt

## 1. 触发与权威

在第一次前端实现完成、后续功能变更、重构、API 变化或存量项目接管时执行本契约。开发前 `prepare` 只产生 PLANNED 产品工程资料，不得写正式 `.trellis/spec/guides/frontend/FRONTEND-ANATOMY.md`。

BP baseline 或已接受的正式 delta 继续拥有产品事实。当前 Trellis task、review range、仓库代码、API 调用、测试和运行时结果只证明当前实现，不能反向修改 BP 语义。frontend-hard-spec 和项目 overlay 拥有工程规范；Anatomy 不复制代码规范、命名规范、目录放置规范或通用最佳实践。

## 2. 维护来源

正式 Anatomy 只读取以下机器来源：

- `outputs/frontend/00_input/**`：BP baseline 和正式 delta；
- `outputs/frontend/10_planned/**`：可选的计划、UI/UX 和业务追溯来源；
- `outputs/frontend/20_verified/**`：开发后实现与证据 sidecar；
- `outputs/handoffs/frontend-to-backend/source/**` 与 `contract.yaml`：可选的后端机器契约。

禁止读取 `.trellis/spec/guides/frontend/FRONTEND-IMPLEMENTATION-BRIEF.md`、`FRONTEND-TO-BACKEND.md`、旧 Anatomy、角色视图或任何其他生成 Markdown 作为编译输入。存量 adoption 可以缺少 `10_planned/**`，但必须绑定有效 BP baseline，并由显式证据建立业务 ID 到当前代码的映射。

## 3. 扫描与证据提升

`scan_frontend_implementation.py` 读取真实仓库，发现 route、页面入口、组件、hook、store、schema/type、API callsite、测试、构建命令和运行配置。静态扫描只能写 `discovered`；它不能凭目录名、文件名或正则把实现提升为 `verified`。

`reconcile_frontend_verification.py` 消费显式 `frontend-verification-evidence`：

```json
{
  "schema_version": 3,
  "document_type": "frontend-verification-evidence",
  "blueprint_sha256": "<sha256>",
  "task_id": "TASK-123",
  "review_range": "base..head",
  "repository_revision": "<revision>",
  "verified_at": "<ISO-8601>",
  "categories": {
    "code": [{"id": "CODE-*", "file_path": "src/a.ts", "file_sha256": "<sha256>", "evidence_refs": ["review:..."]}],
    "api": [{"id": "API-*", "file_path": "src/api.ts", "file_sha256": "<sha256>", "evidence_refs": ["contract-test:..."]}],
    "test": [{"id": "TEST-*", "file_path": "src/a.test.ts", "file_sha256": "<sha256>", "result": "passed", "evidence_refs": ["command:..."]}],
    "runtime": [{"id": "RUNTIME-*", "file_path": "package.json", "file_sha256": "<sha256>", "result": "passed", "evidence_refs": ["browser:..."]}]
  },
  "modules": [{
    "id": "MODULE-ORDER",
    "business_ids": ["REQ-ORDER"],
    "task_ids": ["TASK-ORDER"],
    "page_ids": ["PAGE-ORDER"],
    "state_ids": ["STATE-ORDER"],
    "route_ids": ["ROUTE-*"],
    "code_ids": ["CODE-*"],
    "api_ids": ["API-*"],
    "test_ids": ["TEST-*"],
    "runtime_ids": ["RUNTIME-*"]
  }],
  "drift_items": [{"id": "DRIFT-*", "state": "open|accepted|resolved|stale", "blocking": true, "summary": "..."}],
  "retirements": [{
    "id": "CODE-*",
    "kind": "missing_retired",
    "reason": "明确的删除/替代原因（不得为 TODO 占位）",
    "actor": "FRONTEND-OWNER",
    "replacement_id": null,
    "last_anchor": {"category": "code", "file_path": "src/a.ts", "symbol": "useOrders", "last_verified_file_sha256": "<sha256|null>"}
  }]
}
```

`drift_items` 是本轮显式裁定的漂移；既有的 open + blocking drift 不能靠省略来清除。`retirements` 可选，只能退役当前 `evidence_state: missing` 的记录（种类 `missing_retired`，`last_anchor.category` 必须与记录所在类别一致，同一记录不能同时被验证）。退役后该记录离开 01–04 的活动集合、05 图中的节点与相关边被删除、对应 `DRIFT-<id>-missing` 置为 `resolved` 并写 `resolution_ref: retirement:<id>`，条目连同 `retired_at` 追加进 `06_drift-register.yaml.retirements[]`；之后的扫描原样带入这本台账，不再携带被退役的记录。

扫描侧：missing 记录不再是活文件绑定——去掉 `file_sha256` 与 `line_snapshot`；曾被验证的记录改写为 `last_verified_file_sha256` 并标 `was_verified: true`，其 missing drift 在每一轮扫描中都保持 `blocking`，直到被显式退役或重新出现。

四类 category 均须非空。测试和运行时 evidence 必须为 `passed`；所有带文件坐标的 evidence 必须与当前项目相对路径及 SHA-256 匹配。模块映射必须引用已发现并已提升的记录，形成 BP/business → task/page/state → route/code/API → test/runtime 的闭环。

## 4. Verified sidecar 契约

固定维护：

```text
outputs/frontend/20_verified/
├─ 00_verification-snapshot.yaml
├─ 01_code-anatomy.yaml
├─ 02_runtime-build-map.yaml
├─ 03_api-integration-map.yaml
├─ 04_test-acceptance-map.yaml
├─ 05_traceability-impact-graph.yaml
└─ 06_drift-register.yaml
```

所有文件使用 schema version 3 的 JSON-compatible YAML、LF、稳定排序和项目相对路径。snapshot 绑定 `blueprint_sha256 / task_id / review_range / repository_revision / verified_at`，并保存其余六份 sidecar 的 canonical source digest。

主代码坐标是 `file_path + symbol`。行号只能作为同时绑定 repository revision 与 file SHA-256 的快照。文件移动时保留稳定 ID 和旧坐标；缺失或 hash 失效的坐标标记 `stale/missing`，不能猜测替代实现。

## 5. Anatomy 编译门禁

`compile_frontend_anatomy.py --apply` 仅在以下条件全部成立时写正式手册：

- 有真实前端代码记录；
- snapshot 为 `verified`，其 source digest 与六份 sidecar 一致；
- BP hash、task ID、review range 和 repository revision 在来源间一致；
- code、API、test、runtime 四类均有 verified 证据；
- 每个纳入模块均具有完整闭环；
- 当前文件 hash 与 verification snapshot 一致；
- 没有 `blocking: true` 且仍为 `open` 的 drift；
- 候选正文不含机器绝对路径、秘密、生成 Markdown 输入或工程规范正文。

手册是单一、自包含的中文“产品操作 + 精确代码坐标”接手文档。它必须分开当前已验证实现、计划但未实现内容、后端权威状态和未决 drift；不得把 discovered、planned 或 proposal 表述为当前事实。

## 6. 存量项目 adoption

adoption 使用与正常维护相同的扫描、证据提升和编译门禁。允许没有 v3 planned sidecar，但不允许没有 BP baseline、review range 或四类证据。使用 `--trigger adoption` 记录触发来源。

若目标位置已有非 v3 Anatomy，只有显式 `--adopt` 才可切换。旧文件先原样归档到 `outputs/frontend/90_archive/v2/FRONTEND-ANATOMY.md`，再原子安装 v3 手册。已有 v3 手册发生正文 hash 损坏时，即使指定 `--adopt` 也不得静默覆盖。

## 7. 幂等、原子性与失败处理

所有 writer 默认 dry-run，只有 `--confirm` 或 `--apply` 写入。多文件写入先完整构造并校验候选，再同目录 staging；任一校验或替换失败必须恢复旧 bytes。

相同 BP、task、review range、repository revision、代码 bytes 和 evidence 重跑时，sidecar 与 Anatomy bytes 完全相同，并保持已有文件 mtime。正式 Anatomy 带 `Source-Digest` 与 `Body-SHA256`；直接编辑正文会使 `--check` 失败。错误必须返回非零状态和机器可读 JSON，且不得破坏上一版有效 sidecar 或手册。

## 8. Lifecycle lane receipt

Trellis closeout 需要 Anatomy lane 的机器 receipt。正式编译使用：

```text
compile_frontend_anatomy.py --apply \
  --receipt-output outputs/frontend/20_verified/lane-receipts/anatomy/<task-id>.yaml
```

省略 `--receipt-output` 时，编译器默认按 snapshot 的 task ID 写入上述固定根。receipt 使用 `schema_version=3` 和 `document_type=frontend-anatomy-sync-receipt`；其 `blueprint_sha256`、`task_id`、`review_range`、repository revision 均从同一份 VERIFIED snapshot 派生，禁止由调用者重复声明。它至少包含 `lane=anatomy`、`state=current`、`decision`、`affected_stable_ids`、`changed_outputs`、`validations`、`evidence` 和 `blockers`。只有 Anatomy 通过当前 source digest、正文完整性、四类证据和 drift 门禁后才允许写入 `state=current`；失败时保留上一版有效 Anatomy 与 receipt。相同输入重跑不改 receipt bytes 或 mtime。dry-run 必须同时比较 Anatomy 与默认 receipt，任一缺失或失配都返回 `would_change` 并在 `changed_outputs` 中列出对应路径。`--check` 同时检查指定 receipt 与当前 Anatomy 是否同源，且不写文件。

VERIFIED snapshot 同时输出 `module_results`，每个模块的 `outcome=verified`，并保留非空 `code / frontend-contract / test / runtime` evidence refs，使同一 snapshot 可直接交给 frontend lifecycle reconciliation，不再维护第二份人工证据摘要。
