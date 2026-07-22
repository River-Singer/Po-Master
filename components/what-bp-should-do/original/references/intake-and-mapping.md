# Intake and Evidence Mapping

把所有业务来源登记到 `00_input/source-register.yaml`，把标准化片段写入 `00_input/normalized-evidence/`。不要把来源文件直接当成已确认事实。

## Intake

1. 登记 source ID、类型、版本、日期、owner、authority、状态和 hash。
2. 保留标题、表格、说话人、时间戳、页码、单元格或行号定位。
3. 把来源切成片段级 evidence；不改变原文含义。
4. 从 evidence 拆出原子 claim，并维护六维状态。
5. 先输出覆盖度和关键 gap，再建立业务语义模型。

结构化技术附件只能证明其中明确陈述的业务约束；不得据此让 BP 拥有页面、API transport、代码或物理设计。

## Coverage report

按 scope 和业务集合汇总 complete/partial/missing、evidence 分布、冲突、过期来源和所需 owner 决定。coverage 与 evidence 独立；“写得完整”不等于“已确认”。

## Safety

- 拿不准时降低 evidence 状态，不提高措辞。
- 无法自动解析的格式登记为 gap，不丢弃。
- 大材料分片时始终携带同一 Background Card，并在发布前执行全局去重和双向追踪。
- 不为满足结构而虚构业务内容。
