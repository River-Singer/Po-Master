---
id: backend:index
injection_mode: always
stages: [prepare, implement, check, release]
---
# 后端规范索引模板

本索引维护稳定语义 ID、canonical filename、criticality、injection mode、stages、triggers、依赖和职责摘要。编号只追加，不按重要性重排。

## 使用规则

选择顺序固定为 stage 过滤、always 基线、triggered 命中、显式 reference，最后去重并校验依赖。`criticality` 不参与默认注入计算。

## 协议目录

| No | Semantic ID | Canonical filename | Criticality | Injection | Stages | Triggers | 核心职责 |
|---:|---|---|---|---|---|---|---|
| 01 | `backend:replace-protocol` | `01-replace-protocol.md` | standard | triggered | prepare,implement,check | replace-trigger | 待替换的跨项目职责 |

## 默认注入基线

默认基线只列 `backend:index` 与经过批准的短小 always 协议，实际加载仍须按 stage 过滤。

```text
backend:index
backend:replace-always-protocol
```

## 任务 Trigger 矩阵

| 任务特征 | Trigger | 显式 Reference |
|---|---|---|
| 描述稳定、可识别的任务特征 | `replace-trigger` | `backend:replace-reference-protocol` 或 `-` |

## 协议固定结构

编号协议依次使用 `Scope`、`Non-Scope`、`Terms`、`MUST`、`MUST NOT`、`SHOULD`、`Contract`、`Checklist`、`Examples`、`Anti-patterns`、`Ownership`、`Change Policy`。

## 冲突与责任边界

记录安全、数据完整性、正式契约、项目事实与 Overlay 的优先级，不在索引中复制协议正文。

## 维护规则

新增或修改协议必须同步 canonical 文件、索引行、默认基线或任务矩阵、校验器测试和 provider bytes/hash。
