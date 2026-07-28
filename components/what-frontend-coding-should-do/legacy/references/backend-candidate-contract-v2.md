# 后端能力与候选传输契约 v2

## 权属

先描述业务任务、页面场景、前端状态和验收场景所需的后端能力，再描述候选 transport contract。Frontend 对 capability、endpoint、schema、enum、error 和协议规则只有 `proposal` 权限。只有 accountable `backend-owner` 或 `api-owner` 能凭批准记录提升为 `confirmed` 或 `baseline`；未提升的条目使 Backend Ready 失败。

## 最小机器契约

根文档使用 `schema_version: 2`、`document_type: backend-capability-api-proposal`、`producer_role: frontend` 和 BP hash。每项 capability 关联 business task、page/scene、frontend state、operation 和 acceptance scene。

每项 operation 必须完整说明：operation、method/path、request/response schema、字段语义/类型/可空、enum、errors、auth、permission、idempotency、concurrency/version、transaction/partial success、file transfer、async processing、request/response/error examples 及 Given/When/Then contract acceptance scenes。即使文件或异步不适用，也要写明 `applicable: false` 和理由，禁止静默省略。

使用 `scripts/compile_backend_candidate_contract.py` 校验并编译。命令默认 dry-run；仅 `--confirm` 原子写入 `outputs/handoffs/frontend-to-backend/backend-capability-and-api-proposal.yaml`。编译器只验证 Backend/API owner 已给出的批准，不代替 owner 作出批准。
