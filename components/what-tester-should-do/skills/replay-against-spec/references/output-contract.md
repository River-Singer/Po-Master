# 输出契约

`replay-against-spec` 每次调用产出到：

```
outputs/skill-invocations/<YYYYMMDD-HHmmss>-replay-against-spec/
├── report.md
├── summary.html
├── report-data.json
└── evidence/
    ├── spec-snippets/
    ├── matrix-snapshot.yaml
    └── code-coordinates.md
```

## report.md（主报告，人类可读）

必须包含：

1. **一句话结论**：`本轮复盘 <checklist 总数> 条条款，其中 <hit_count> 条疑似违规。`
2. **checklist 分组**：
   - A. `MUST NOT` / 禁止条款；
   - B. `MUST` / 必须条款；
   - C. action-responsibility matrix 一致性；
   - D. 字段名 / 口径一致性（人工判断）。
3. 每组下列出：条款 ID、来源 file:line、原文摘录、主 agent verdict、建议动作。
4. 结尾**放行建议**：`allow-closeout | block-closeout | needs-user-confirmation`。

## summary.html（摘要，人类可读）

必须是由同一份扫描结果确定性生成的单文件 HTML，使用 UTF-8、对所有
用户输入和路径做 HTML escaping，不依赖远程资源，并链接回 `report.md`。

## report-data.json（机器可读）

结构：

```json
{
  "meta": {
    "task_id": "<t>",
    "review_range": "<git range or scope>",
    "project_root": "<path>",
    "generated_at": "<ISO-8601>",
    "spec_scan_scope": ".trellis/spec/**"
  },
  "checklist": {
    "must_not": [
      {
        "id": "must-not-1",
        "source_file": ".trellis/spec/frontend/xxx.md",
        "source_line": 42,
        "matched_by": "MUST NOT",
        "rule_text": "MUST NOT ...",
        "verdict": "hit|clear|ambiguous",
        "notes": "<主 agent 判断依据>"
      }
    ],
    "must": [
      {
        "id": "must-1",
        "source_file": ".trellis/spec/backend/yyy.md",
        "source_line": 10,
        "rule_text": "MUST ...",
        "implementation_verdict": "implemented|missing_impl|ambiguous",
        "test_coverage_verdict": "covered|uncovered|ambiguous",
        "notes": "<主 agent 判断依据>"
      }
    ],
    "matrix": {
      "state": "present|matrix_not_found",
      "matrix_path": "outputs/frontend/10_planned/10_action-responsibility-matrix.yaml",
      "entries": [
        {"action_id": "a1", "verdict": "matched|missing_impl|matrix_absent"}
      ]
    },
    "field_consistency": [
      {"description": "<主 agent 描述>", "verdict": "consistent|inconsistent|ambiguous"}
    ]
  },
  "summary": {
    "must_not_hit": 0,
    "must_missing_impl": 0,
    "must_uncovered": 0,
    "matrix_missing_impl": 0,
    "closeout_recommendation": "allow-closeout|block-closeout|needs-user-confirmation"
  }
}
```

## evidence/

- `spec-snippets/`——每条 checklist 条目引用的 spec 段落原文快照；
- `matrix-snapshot.yaml`——扫描时刻的 matrix 快照（若存在）；
- `code-coordinates.md`——主 agent 记录的代码坐标（文件、行、符号名），供后续复核。

## 一致性校验

- `summary.must_not_hit` == `checklist.must_not[verdict=hit].length`；
- `summary.must_missing_impl` == `checklist.must[implementation_verdict=missing_impl].length`；
- `summary.must_uncovered` == `checklist.must[test_coverage_verdict=uncovered].length`；
- `summary.matrix_missing_impl` == `checklist.matrix.entries[verdict=missing_impl].length`；
- `closeout_recommendation`：
  - `allow-closeout`：全 clear/matched/covered；
  - `block-closeout`：任意 `must_not_hit > 0` 或 P0 级 missing_impl；
  - `needs-user-confirmation`：仅 ambiguous 或非 P0 missing_impl。

## 路径规范

- 所有路径为项目根相对 POSIX；
- `--output-dir` resolve 后必须严格位于
  `<project-root>/outputs/skill-invocations/**`，且不能是 invocation root
  本身；拒绝 `..`、兄弟前缀、绝对外部路径、symlink/junction escape 与
  已有非空目标，失败前不得创建任何目录；
- 时间戳为报告生成时间，`YYYYMMDD-HHmmss` 补零；
- 报告目录一旦生成不可原地修改；后续复盘新建目录。
