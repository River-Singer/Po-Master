# Skill 目录公约

`pomaster/references/skills/**` 是外部 skill 的**只读参考镜像**，服务于 PoMaster 的意图路由（SOP 节点 → skill 推荐）。它**不是** component，不占 `fixed_component_ids` 名额，不进 `output_ownership` 表。

## 三条硬性边界

1. **只读参考，不进治理流水线**
   - `references/skills/**` 下的任何 `SKILL.md` / `scripts/` / `templates/` / `references/` 都**不能**通过 `governance_sync.py` 类流程被写入 `.trellis/spec/**`。`governance_sync.py` 只服务于 `frontend-hard-spec` 一个组件。
   - 若某个 skill 内附 `scripts/`，PoMaster **不主动调用**；由主 agent 与用户在推荐阶段显式确认后再执行。`router.py` 输出必带 `execution_hint: manual_invoke_only`。

2. **保持 pomaster 组件契约**
   - v5 起 `fixed_component_ids` 由 5 个 core + N 个 role 组成（当前 role 数为 4：architect / tester / designer / documenter）。`references/component-contract.md` 明文该分层。
   - Sub-skill 归属通过两处双写：
     - 物理位置：`components/<role>/skills/<skill-name>/`
     - 索引字段：`references/skill-index.md` 每条 `owner_component: what-<role>-should-do`
   - `verify_directory_lock.py` 只做 `controlled_children` allowlist 校验；不对 sub-skill 内容做 byte lock（sub-skill 视为可迭代的外部资源，不像 vendored core zone 那样字节锁定）。

3. **中英并行，`.zh.md` 是影子**
   - 每个 skill 目录的原始 `SKILL.md` **保留上游 byte-exact 原文**（可能是英文、中文或其他）；不得直接翻译原文。
   - 中文翻译与 SOP 节点归属通过并列的 `SKILL.zh.md` 影子文档提供。`.zh.md` 是 PoMaster 侧的产物，可以自由修改；上游 skill 升级时只需替换原 `SKILL.md`，`.zh.md` 独立维护。

## SKILL.zh.md 影子文档规范

Frontmatter 4 字段（YAML）：

```yaml
---
sop_node: N0        # 主节点 ID：N0-N8 或 X-DBG / X-EXT / X-META / X-REF
triggers:           # 关键字数组，用于 router.py 命中打分
  - 仓库审查
  - 目录结构
  - repo audit
owner_component: what-architect-should-do   # 主 owner role component ID；跨切面 skill 若无 role owner 才填 null
external_dependencies: []                    # 数组：Rust CLI / Chrome for Testing / Playwright / ImageMagick 等
---
```

正文内容（自由格式，建议顺序）：

1. **一句话中文摘要**（≤ 60 字）
2. **适用场景**（何时触发）
3. **产出契约**（输入/输出路径、外部脚本调用方式）
4. **与 pomaster 组件的边界**（如何避免与 owner component 冲突）
5. **overlaps_with**（明确同类替代的其他 skill ID，用于 router 去重提示）
6. **外部依赖警告**（若 `external_dependencies` 非空）

## skill 归类

新增 skill 时：

1. 按 `sop-node-map.md` 判定归属节点，找到对应 role component（架构类 → architect，测试/调试类 → tester，视觉类 → designer，文档类 → documenter；跨切面且无自然 role owner 的走 X-EXT / X-META / X-REF）。
2. **有 role owner 的情况**：sub-skill 放入 `components/<role>/skills/<skill-name>/`，保留原 skill 目录 byte-exact。
3. **无 role owner 的情况**（X-EXT / X-META / X-REF）：放入 `references/skills/<X-slug>/<skill-name>/`，同样保留 byte-exact。
4. 新建 `SKILL.zh.md` 影子文档；`owner_component` 字段写对应 role ID 或 `null`。
5. 在 `references/skill-index.md` 追加条目，`path` 用实际物理路径。
6. 更新 `manifests/components.lock.yaml` 的 `controlled_children`：新增 skill 目录的每一级 allowlist。
7. 更新 `SKILL.md` 的 `<!-- DIRECTORY_LOCK -->` 树。
8. 重算 `canonical_tree_sha256`（`hash_component_tree.py` 对涉及子树递归 hash 后手写入）。
9. 走完 `verify_directory_lock.py` → `publish_skill.py --verify-only` → `--confirm`。

## 去重与共存

同一 SOP 节点内出现能力重叠的 skill 时（例如前端测试 ×3、视觉 handoff ×4），**PR-1 不强制去重**：

- 在 `skill-index.md` 各条目的 `overlaps_with: [id...]` 字段透明标记。
- `router.py` 在推荐时会附带 overlaps 列表，让主 agent 与用户按当前上下文自选。
- 基于真实使用日志（`outputs/.pomaster/router-log/` 未来若引入）在后续 PR 阶段拍板收敛。

## 禁止事项

- 禁止把 skill 提升为 component（除非走 v5→v6 结构迁移，见 `structure-migration.md`）。
- 禁止在 `.zh.md` 里复写原 `SKILL.md` 全文（那是翻译，不是影子）。
- 禁止在 skill 目录内新增指向 `.trellis/spec/**` 或 `outputs/**` 的写入路径。
- 禁止让 `router.py` 触发 skill 执行或写盘（读 skill-index + stdout JSON 输出为止）。
