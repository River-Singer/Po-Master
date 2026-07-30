# replay-against-spec

对照 `.trellis/spec/**` 复盘当前 task 的代码与证据，检出：

1. 代码违反 spec 明令禁止的 pattern（`MUST NOT` / `禁止` / `不允许` 段）；
2. spec 条款没有对应代码覆盖；
3. `10_action-responsibility-matrix.yaml` 中登记的 action 是否与代码实际实现一致；
4. 测试未覆盖的 spec 条款。

## 与 quality-architecture-gate 的关系

- `quality-architecture-gate` 的 `ARCH` 类别检查**目录/依赖/公开入口**等纯代码结构违规；
- `replay-against-spec` 检查**代码与 spec 的语义一致性**——语义层，而非结构层。

两者互补，可分别独立调用。

## 触发方式

- `/replay-against-spec`；
- “复盘代码对照 spec”；
- “检查代码是否符合 spec”。

## 输出目录

`outputs/skill-invocations/<YYYYMMDD-HHmmss>-replay-against-spec/`

- `report.md` — 人类可读复盘报告（主报告）；
- `summary.html` — 确定性、离线可读的 HTML 摘要；
- `report-data.json` — 机器可读结构化数据；
- `evidence/` — 引用的 spec 片段、matrix 快照、代码坐标。

## MVP 精度

先做“清单对照”型检测：把 spec MUST NOT / action-responsibility matrix / 代码实际实现列出，让主 agent 与用户逐条判断。**不做 AST 级语义比对**——那属于后续 skill 迭代。

## 见

- [SKILL.md](SKILL.md) — 完整调用协议；
- [references/spec-violation-catalog.md](references/spec-violation-catalog.md) — 违规目录；
- [references/output-contract.md](references/output-contract.md) — 输出契约；
- [scripts/replay.py](scripts/replay.py) — 复盘脚本 MVP。
