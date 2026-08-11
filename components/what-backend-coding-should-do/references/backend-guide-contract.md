# Backend Guide 编译契约

## 固定目标

| Guide | ID | 来源 | canonical target |
|---|---|---|---|
| Brief | `guide:backend:brief` | `00_input/**`、`10_planned/**` | `.trellis/spec/guides/backend/BACKEND-IMPLEMENTATION-BRIEF.md` |
| Anatomy | `guide:backend:anatomy` | 完整 `20_verified/**`、当前事件同范围 active verified receipt、五类显式原始证据 | `.trellis/spec/guides/backend/BACKEND-ANATOMY.md` |

## 完整性格式

固定 frontmatter 键顺序为 `id / owner / authority / status`。`owner` 固定为
`what-backend-coding-should-do`，`authority` 固定为 `canonical`。其后依次写
`POMASTER-GENERATED`、`Source-Digest`、`Body-SHA256`。

Source digest 对按项目相对路径排序的来源路径、角色、原始 SHA-256 和字节数计算；body hash
只覆盖 `#` 开始的最终正文。相同输入必须生成 byte-identical UTF-8/LF bytes。

## 命令与状态

compiler 默认 dry-run；`--confirm` 使用同目录临时文件和 `os.replace` 原子替换；
`--check` 重新编译并要求 canonical target byte-identical，且与 `--confirm` 互斥。

Brief 只接收完整的 `00_input/**` 与 `10_planned/**`，planned 输入不得声明已实现或已验证。
Anatomy 必须同时满足：

- 所有固定 `20_verified` 主文档存在、状态为 `verified`、无占位，并各自绑定原始证据；
- 当前 snapshot task 派生的 active receipt 为 `verified`，且与 verification snapshot 的
  task、review range、repository revision 和 BP baseline 完全一致；历史 task receipt
  继续逐份校验状态、完整 scope 与路径 task 自洽；receipt 与 snapshot 的 task/review/
  revision/BP 字段只作为当前事件 admission，不进入 Anatomy 正文或 Source-Digest；
- 使用 `evidence_path[repository-code]`、`evidence_path[migration-schema]`、
  `evidence_path[api-contract]`、`evidence_path[tests]` 与
  `evidence_path[runtime-deployment]` 绑定五个不同的项目内原始文件。

原始证据不得来自 `.trellis/**` 或任何 `outputs/**`，不得是 generated Markdown，不得经过
symlink、junction 或 reparse point，也不得使用绝对路径或 `..` 逃逸。receiver/handoff receipt
只通过固定 trusted lane 加载，不得作为实现自证。

每次成功维护在 `outputs/backend/20_verified/receipts/events/**` 追加 immutable event；
并在 `outputs/backend/20_verified/maintenance-events/<event-id>.receipt.yaml` 保存其不可变
聚合收据；
`08-current-state.yaml` 以稳定 `subject_id: backend-anatomy` 和 `latest_event_id` 指向链头。
事件分别记录 `authority_sha256`、`facts_sha256`、`artifact_sha256` 与
`provenance_sha256`。`<task>.verified.md` 和 `<task>.maintenance.yaml` 只是 latest-by-task
兼容视图；同 task 的不同 review 由 event 路径保留，不得改写历史 event。

planner 的 `read_set_sha256` 是 `{项目相对路径: 原始字节 SHA-256 或 null}` 映射，事务在
writer lock 内逐路径重读并执行 CAS。`rebind`/`takeover` 是独立、dry-run-first 动作，必须
显式提供 actor 与 reason；它们仍执行当前 verified source、五类 evidence、scope 与内容冲突门禁。

旧 Brief/Anatomy 不作为正常编译输入。发现 migration-only root 时 compiler 明确阻断，避免
隐式删除和双写。任何校验失败都发生在 canonical write 之前，已有 guide bytes 必须保持不变。
