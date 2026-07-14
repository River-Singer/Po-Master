# 流程图生成指南

v0.3 策略：**简单流程直接生成 Mermaid/PlantUML；复杂流程（跨角色/跨系统/多分支）必须先出 Process IR，过第五节门禁后再渲染。** 原则——不要一套语言承担所有类型的图。（IR 的机器校验器见 `BACKLOG.md`，本轮靠门禁 checklist 把关。）

## 一、按图类型选语言

| 图类型 | 语言 | 说明 |
| --- | --- | --- |
| 普通流程图 | **Mermaid `flowchart`** | 语法短、LLM 成功率高、md 内可预览 |
| 状态图 | **Mermaid `stateDiagram-v2`** | 状态迁移 |
| 时序图 | **Mermaid `sequenceDiagram`** | 跨系统调用顺序 |
| 跨角色/跨系统泳道业务流程 | **PlantUML 活动图** | `partition` 表达泳道，控制力强 |
| 系统上下文/数据流/数据血缘/架构 | Mermaid `flowchart` 或 PlantUML 组件图 | v1 用 Mermaid 即可 |

> 限制：Mermaid 复杂泳道布局不稳，**跨系统泳道一律用 PlantUML**。

## 二、Mermaid 示例

普通流程图：
```mermaid
flowchart TD
    A([开始]) --> B[选择可结算合同]
    B --> C[填写支付申请]
    C --> D{校验是否通过?}
    D -- 是 --> E[提交审批]
    D -- 否 --> F[返回错误信息]
    F --> C
    E --> G([结束])
```

状态图：
```mermaid
stateDiagram-v2
    [*] --> 草稿
    草稿 --> 待审批: 提交
    待审批 --> 已审批: 审批通过
    待审批 --> 草稿: 驳回
    已审批 --> [*]
```

时序图：
```mermaid
sequenceDiagram
    participant 供应商
    participant 本系统
    participant 外部审批系统
    供应商->>本系统: 提交申请
    本系统->>外部审批系统: 调用审批接口
    外部审批系统-->>本系统: 返回审批状态
    本系统-->>供应商: 展示结果
```

## 三、PlantUML 跨系统泳道示例

用 `partition` 表达泳道（角色/系统）：
```plantuml
@startuml
title PROC-001 创建支付申请
partition "供应商" {
  start
  :选择可结算合同;
  :填写支付申请;
  :上传附件;
}
partition "本系统" {
  :保存申请;
  :调用外部检查接口;
  if (检查通过?) then (是)
    :提交审批;
  else (否)
    :返回错误信息;
    stop
  endif
}
partition "外部审批系统" {
  :执行审批;
  if (审批通过?) then (是)
    :返回已审批状态;
  else (否)
    :返回拒绝或补充材料;
  endif
}
partition "本系统" {
  :更新申请状态;
}
stop
@enduml
```

## 四、流程图在文档中的展示模板

每个流程图固定配套（流程图 + 流程注释 + 场景说明 三件套）：
1. **图头信息**：图号（如 图 5-1）、标题、关联 PROC-xxx、关联 SCN-xxx
2. **流程图**（Mermaid/PlantUML 代码块）
3. **流程步骤表**：步骤号 | 动作 | 角色/系统 | 输入 | 输出 | 关联 RULE/REQ
4. **异常分支表**：触发条件 | 走向 | 处理 | 关联 ISSUE
5. **关联场景**：SCN-xxx

## 五、流程图质量门禁（生成后必检）

- [ ] 每个图有明确开始和结束
- [ ] 每个判断节点的出口都有条件名称
- [ ] 不存在孤立节点 / 无法到达的节点
- [ ] 正常路径、失败路径、取消路径均有归宿
- [ ] 每个节点属于明确泳道
- [ ] 角色泳道与系统泳道不混用
- [ ] 手工步骤 / 系统步骤 / 线下步骤语义有区分
- [ ] 节点名称统一"动词+对象"
- [ ] 复杂规则不塞进图——改用规则 ID（RULE-xxx）或决策表
- [ ] 节点关联的 REQ / API / RULE ID 在文档中真实存在
- [ ] 图源代码与文档版本一致
- [ ] **只能依据调研材料生成，不得自行补造业务规则**

## 六、Process IR（YAML）——复杂流程强制

复杂流程（跨角色/跨系统/多分支）**必须**先产出 Process IR，过第五节门禁后再渲染为 PlantUML/Mermaid；简单流程可直接画。IR 是中间表示，便于校验和多语言渲染：

```yaml
diagram_id: PROC-001
title: 创建支付申请
type: business_process        # business_process | state | sequence | architecture
level: L2                      # L0 总体 | L1 端到端 | L2 详细子流程
actors: [{id: supplier, name: 供应商, type: role}]
systems: [{id: rise, name: 本系统}, {id: epms, name: 外部审批系统}]
nodes:
  - {id: S001, type: start, lane: supplier, label: 开始}
  - {id: A001, type: human_task, lane: supplier, label: 选择可结算合同, requirement_ids: [REQ-F-001]}
  - {id: A002, type: system_task, lane: rise, label: 获取合同支付信息, interface_id: API-001}
  - {id: G001, type: exclusive_gateway, lane: rise, label: 检查是否通过, rule_ids: [RULE-001]}
  - {id: E001, type: end, lane: rise, label: 提交完成}
edges:
  - {from: S001, to: A001}
  - {from: A001, to: A002}
  - {from: A002, to: G001}
  - {from: G001, to: E001, condition: 检查通过}
exceptions:
  - {node: G001, condition: 检查失败, action: 返回错误并允许修改}
```

IR 的价值：可校验节点遗漏、判断分支条件、自动生成步骤表、同时生成 Mermaid/PlantUML/BPMN、可追踪到需求/规则/接口/验收。（机器校验器见 `BACKLOG.md`，本轮用第五节门禁清单把关。）
