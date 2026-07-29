# 任务注入矩阵模板

| 任务特征 | Trigger | 显式 Reference |
|---|---|---|
| 描述稳定、可识别的任务特征 | `replace-trigger` | `backend:replace-reference-protocol` 或 `-` |

矩阵只产生候选 trigger；`reference` 协议必须在“显式 Reference”列列出并通过 `--protocol` 展开。最终结果仍须经过 stage、injection mode、依赖和冲突过滤。
