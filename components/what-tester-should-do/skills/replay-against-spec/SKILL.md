---
name: replay-against-spec
description: 对照 .trellis/spec/** 复盘当前 task 的代码与证据，检出代码违反 spec 明令禁止的 pattern、spec 条款无代码覆盖、action-responsibility matrix 中登记 action 与代码实际实现不一致、测试未覆盖的 spec 条款四类语义违规。当需要在 closeout 之前判断“这个 task 的代码是否真的符合 spec”，或在质量门禁之后追加语义级复盘时使用。与 quality-architecture-gate 的 ARCH 类别（目录/依赖/公开入口结构违规）互补：本 skill 检查语义一致性，ARCH 检查结构一致性。
---

# 对照 spec 复盘代码

## 1. 目标

本 skill 回答一个问题：**当前 task 的代码是否真的符合 `.trellis/spec/**` 里已声明的约束？**

“符合”被拆成四条独立判据：

1. **代码没触碰 spec 明令禁止的 pattern**——扫 spec 里出现的 `MUST NOT`、`禁止`、`不允许`、`Do not` 等禁止语，与 diff/repo 中出现的实际代码/API/命名对照；
2. **spec 条款有代码覆盖**——如果 spec 里列了 N 条 `MUST` / “必须” 的行为约束，代码里应能定位到实现；
3. **action-responsibility matrix 与代码一致**——`outputs/frontend/10_planned/10_action-responsibility-matrix.yaml` 里登记的每个 action 要能在代码里找到；代码里能识别出的 action 也要在 matrix 里；
4. **测试覆盖 spec 条款**——每条 `MUST` 至少有一个测试用例覆盖，否则记为“无测试覆盖”。

**MVP 精度**：清单对照，不做 AST 级语义比对。脚本产出 checklist，主 agent 与用户逐条 replay 判断是否违规。

## 2. 调用方式

**必须由用户显式调用，禁止后台静默执行。**

触发方式：

- `/replay-against-spec`
- “复盘代码对照 spec”
- “检查代码是否符合 spec”
- “看看这个 task 的代码有没有违反 spec”

开始时宣布：

> 正在使用 replay-against-spec 技能对照 spec 复盘代码。

## 3. 输入

事前阶段读取（顺序）：

1. `.trellis/spec/**`——所有 `.md` 文件；抓 `MUST NOT` / `禁止` / `不允许` / `Do not` / `MUST` / `必须` 段作为对照条目；
2. `outputs/frontend/10_planned/10_action-responsibility-matrix.yaml`（若存在）；
3. 当前 task 的 diff / review-range（用户提供或从 `.trellis/tasks/<task>/` 推断）；
4. `outputs/frontend/20_verified/**` 与 `outputs/backend/20_verified/**` 已存在的证据。

不主动跑构建、测试或部署命令；只读文档 / 源码 / 已有报告。

## 4. 事中：清单对照

按下述四步分别产出 checklist，写入 `report-data.json`：

### 步骤 1：MUST NOT / 禁止清单

递归扫描 `.trellis/spec/**/*.md`，抓：

- `MUST NOT` 段（含其后续说明的一段文本，段落终止于下一空行）；
- 中文“禁止 / 不允许 / 不得”段；
- `Do not` / `Don't` 段。

对每条 MUST NOT，输出：

```yaml
- id: must-not-<n>
  source_file: .trellis/spec/frontend/xxx.md
  source_line: 42
  rule_text: |
    <抓到的段落原文>
  ai_review_needed: 主 agent 判断 diff/repo 是否触发本条
```

### 步骤 2：MUST / 必须清单

同样抓 spec 里的 `MUST` / “必须” 段。对每条输出条目，交主 agent 判断代码是否实现。

### 步骤 3：action-responsibility matrix 对照

若 matrix 存在：

- 列出 matrix 里所有 action ID + disposition；
- 由主 agent 交叉核对 diff / repo，标记 `matched | missing_impl | matrix_absent`。

若 matrix 不存在：跳过，标记 `matrix_not_found`。

### 步骤 4：测试覆盖对照

对步骤 2 抓到的每条 MUST，由主 agent 判断是否有测试用例（unit/integration/e2e）覆盖：`covered | uncovered | ambiguous`。

## 5. 事后：输出契约

每次调用产出到 `outputs/skill-invocations/<YYYYMMDD-HHmmss>-replay-against-spec/`：

- `report.md`——人类可读主报告，含四步 checklist 与主 agent 的 replay 判断；
- `summary.html`——确定性、离线可读的 HTML 摘要；
- `report-data.json`——机器可读结构化数据；
- `evidence/`——引用的 spec 片段、matrix 快照、代码坐标。

具体字段见 [references/output-contract.md](references/output-contract.md)。违规目录与判定规则见 [references/spec-violation-catalog.md](references/spec-violation-catalog.md)。

## 6. 边界

- 不写 `.trellis/spec/**`、`outputs/frontend/**`、`outputs/backend/**`、`outputs/bp/**`；`--output-dir` resolve 后必须是 `outputs/skill-invocations/` 的非空命名子目录，越界、`..`、link escape 和已有非空目录都拒绝且不写盘；
- 不自动修复违规——仅报告，修复由 spec/代码 owner 决定；
- 不替代 `quality-architecture-gate` 的 ARCH 类别（后者检查目录/依赖/公开入口纯结构违规）；
- 不做 AST 级语义比对；MVP 走清单对照 + 人类 replay 判断。

## 7. 与 audit-spec-intrusion 的关系

- `audit-spec-intrusion`（挂在 what-frontend-coding / what-backend-coding）扫的是**spec 本身**——检出 spec 里有没有被塞入 secrets / 测试日志等违规内容；
- `replay-against-spec`（本 skill）扫的是**代码**——对照 spec 检出代码是否违反 spec。

两个技能方向相反，互补。

## 8. 脚本

`scripts/replay.py` 实现步骤 1-4 的清单抓取（正则 + 文件遍历）；不含 AST。执行示例：

```bash
python scripts/replay.py --project-root <项目根> \
    --output-dir outputs/skill-invocations/<t>-replay-against-spec
```

脚本在被 pomaster 主 agent 与用户显式确认后手动执行，不静默跑。
