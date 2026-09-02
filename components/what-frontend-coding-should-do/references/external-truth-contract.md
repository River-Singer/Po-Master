# External Truth Contract（外部真相对齐输入形态）

> 状态：CONTRACT ｜ Owner 组件：what-frontend-coding-should-do ｜ 落地来源：doc/pomaster-retrospective.md §二.4（2026-09-02 任务批次 5）

## 目的

复盘发现臆造端点能长期存活在事实源里（mock-contract 臆造了 openapi 不存在的端点、api-requirement-registry 15 条 operation_id 是臆造符号 ID），根因是「registry 与外部真相（openapi.yaml / 后端契约）之间没有机器对齐」。本契约定义消费项目向 PoMaster 提供**外部真相索引**的输入形态；validator 在索引存在时强制对齐（opt-in by file existence，机制内 fail-closed）。

## 硬规则回顾（复盘 §三）

openapi.yaml 是后端契约唯一事实源。任何未在 openapi.yaml 中记录的接口，前端不得自造；例外状态必须在事实源中显式登记（ACCEPTED / NEEDS_BACKEND_REVIEW / MOCK_PENDING_BACKEND）。

## 输入文件

固定路径（不可配置，opt-in 即「文件是否存在」）：

```
outputs/frontend/00_input/external-truth/openapi-index.yaml
```

形态（JSON-formed YAML，`yaml.safe_load` 可解析）：

```yaml
endpoints:
  - path: /api/v1/equipment/list        # 必填，openapi path 原文
    method: get                          # 可选
    operation_id: listEquipment         # 可选，openapi operationId 原文
  - path: /api/v1/buc/detail
    method: post
    operation_id: getBucDetail
```

规则：

1. **由谁产出**：消费项目从其 `openapi.yaml` 导出（PoMaster 不做导出器——openapi.yaml 在消费项目侧，PoMaster 是通用件）。导出可以是脚本、CI 步骤或人工一次性生成；建议与 openapi.yaml 变更联动再生成。
2. **存在即强制**：文件存在时 validator 对齐检查 fail-closed——索引不可解析、结构不符、endpoints 条目缺 path、path 重复登记，全部报错。
3. **不存在即静默**：项目未接入外部真相工具链时，对齐检查整段跳过，不回溯阻断。
4. **不注册 document_type**：索引是 00_input 侧的对齐输入，不是治理事实源，不进 contract-index / schema bundle（避免 document_type 全套连锁）；结构约束由 validator 内置检查 + 本契约文档承担。

## 对齐语义（当前范围）

| 检查 | 触发 | 结果 |
| --- | --- | --- |
| 索引可解析 + 结构合法 | 索引文件存在 | fail-closed |
| endpoints[] 条目 path 必填、不重复 | 索引文件存在 | fail-closed |
| `mock-contract.scenarios[].endpoint` 必须命中索引 `path` 或 `operation_id` | 索引存在且 mock-contract 存在 | fail-closed（臆造端点/operationId） |

命中语义：endpoint 字符串精确匹配索引中任一 `path` 或 `operation_id`（忽略首尾空白；`TODO` 占位跳过）。

## 二期（未做，复盘 §二.4 的其余项）

- `field-semantic-registry` / `data-model-registry` ↔ spec §3 字段表对齐：spec 是自由 Markdown，无常形输入，需要先定义 spec 字段表机读形态。
- `navigation-structure` ↔ HANDOFF 叶页数对齐：同上，HANDOFF 是自由文本。
- 索引的 method 级对齐（当前 path/operation_id 已覆盖复盘场景）。
