# 取材与覆盖度映射（Intake & Mapping）— Evidence 层

对应工作流 **Phase 1 Evidence**：读取材料，抽取原子 claim（见 `atomic-claims.md`），映射到 25 章（见 `mapping-rules.md`），先产出覆盖度报告。

## 一、读取材料

按文件类型取文本（保留标题层级与表格——它们承载结构）：

| 类型 | 读取方式 |
| --- | --- |
| `.docx` | python-docx：遍历 `paragraphs`（取 `text` 与 `style.name` 识别层级）+ `tables`（行列文本） |
| `.md` | 直接读全文，按 `#`/`##`/`###` 识别层级，识别表格与代码块 |
| `.txt` | 直接读全文（无层级，靠语义分段） |
| `.pdf`/`.pptx`/`.xlsx`/图片/Visio/JSON/SQL | **暂不支持自动解析** → 见 `BACKLOG.md`；本轮提示用户转为文本或人工补录，并标 `【信息缺失】` |

读取**强制 UTF-8**，避免 Windows 中文乱码（`PYTHONUTF8=1` / `-X utf8`）。

python-docx 示例：
```python
import docx
d = docx.Document("draft.docx")
for p in d.paragraphs:
    style = p.style.name if p.style else ""   # Heading 1/2/3 → 层级
    text = p.text.strip()
    if text: ...                               # 保留 (style, text)
for tb in d.tables:
    for row in tb.rows:
        cells = [c.text.strip() for c in row.cells]   # 表格 → 决策表/字段字典/规则
```

## 二、收集全部来源材料

除主草稿外，主动收集：访谈转写稿、录音时间戳索引、业务制度、操作手册、历史需求、Excel、系统截图说明、数据样本、接口文档、会议纪要。每条编号：`INT-访谈` / `DOC-文件` / `IMG-截图`。

## 三、抽取原子 claim（最小单位 = claim，不是段落）

不要直接拿几万字生成文档，也不要以"自然段"为单位分类（一句话常含多个事实）。按 `atomic-claims.md`：

1. **拆**：每句拆成原子 claim（一条不可再分的事实）。
2. **分类**：每个 claim 用 34 类 taxonomy 打 `claim_type[]`（见 `atomic-claims.md`），不再是旧的 7 类。
3. **填 schema**（六维 + 引用 + 权限，完整见 `atomic-claims.md`）：`claim_id / source_ref / raw_span / claim / claim_type[] / entities[] / coverage_status / evidence_status / applicability / maturity / approval_state / effective_state / evidence_refs[E-xxx] / inference_allowed / related_sections[]`。
4. **多映射**：一个 claim 允许映射多个章节。

claim 示例（完整 schema 见 `atomic-claims.md`）：
```yaml
- claim_id: CLM-014
  source_ref: INT-002@00:18:35
  raw_span: "提交审核前要检查关键字段和附件是否完整"
  claim: 审核前需检查数据完整性
  claim_type: [business_rule]
  evidence_status: reported      # → 正文【已陈述·待确认】（不是【已确认】）
  coverage_status: partial
  related_sections: ["10.x.7", "11"]
```

## 四、映射到章节（Phase 3 Knowledge 的输入）

按 `mapping-rules.md` 的**决策表**把 claim 映射到主章节与关联对象；允许多章节，全部记入 `related_sections`。来源冲突时按权威等级裁决（见 `mapping-rules.md`）。

## 五、覆盖度报告（先交用户确认再写正文）

把 claim 按章节归并，产出下表。**状态只描述"有没有/全不全"（coverage 维度），与"可不可信"（evidence）分开。**

| 章节 | coverage | 现有内容摘要 | 主要来源 | evidence 概况 | 缺口提示 |
| --- | --- | --- | --- | --- | --- |
| 0 文档治理 | partial | 有版本无签字 | DOC-草稿 §1 | reported | 缺确认签署 |
| 5 现状业务分析 | complete | 含 AS-IS 流程 | INT-001/002 | reported | — |
| 12 状态与生命周期 | missing | — | — | — | 见附录 B |

`coverage` 取值：`complete`（必填字段齐全）/ `partial`（有主题但字段不全，见 `definition-of-complete.md`）/ `missing`（无）。

## 六、从 claim/章节 到正文 的转换规则（★ 已修订）

> **核心变化：`【已确认】` 与 coverage 无关，只由 evidence_status 决定（见 `status-model.md`）。**

| 状态组合 | 正文处理 | 标签 | 附录 |
| --- | --- | --- | --- |
| coverage=complete & evidence=confirmed | 进正文 | `【已确认】` | — |
| coverage=complete & evidence=reported | 进正文 | `【已陈述·待确认】` | A |
| coverage=partial | 已有部分进正文，缺字段占位 | `【已陈述·待确认】`+`【信息缺失】`（列缺字段） | A / B |
| coverage=missing | 正文占位"本节待补充" | `【信息缺失】` | B（高价值→F） |
| evidence=conflicting | 进正文 | `【信息冲突】` | C |
| evidence=inferred | 进正文 | `【推断】` | D |
| evidence=unsupported | 进正文 | `【待核来源】` | A |
| applicability=not_applicable | 写明原因+证据 | （N/A，不算缺失） | — |
| applicability=deferred | 注明推迟到后续版本 | （不算缺失） | — |

> 正文标签显示规则见 `labels-and-marking.md` 第四节：claim 层全量标注，正文层只标非已确认/关键。

## 七、大文档分片（暂为待办）

材料过大（几百页/多附件）时：本轮仅提示"建议分块处理并二次全局校验"；完整分片/去重/跨块冲突机制见 `BACKLOG.md`。

## 八、取材底线

- 只用材料**真实存在**的信息，不得凭领域常识补造。
- 拿不准 evidence 时**就低不就高**：宁可 `reported`/`unsupported`，不得擅升 `confirmed`。
- 来源不可追溯 → `evidence_status: unsupported`，正文 `【待核来源】`。
