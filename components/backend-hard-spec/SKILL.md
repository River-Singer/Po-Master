---
name: backend-hard-spec
description: 安装、升级、校验并按任务选择 backend-hard-spec 通用协议和可组合 stack overlays。
---

# 后端硬规范 Provider

本组件只拥有 provider authoring source 与消费项目 `.trellis/spec/backend/**` 的 managed
baseline。项目专属规范属于 `.trellis/spec/backend-project/**`；项目事实与证据属于
`outputs/backend/**`；backend living manuals 属于
`what-backend-coding-should-do` compiler。

五层边界不得互换：BP 是业务权威，`.trellis/spec/backend/**` 是通用规则，
`.trellis/spec/backend-project/**` 是项目专属开发约定，`outputs/backend/**` 与 handoff
lanes 是机器事实/任务证据，`.trellis/spec/guides/backend/**` 是确定性编译的阅读视图。

## 加载顺序

1. 读取本文件与 [README.md](README.md)。
2. 校验 provider catalog、固定章节、metadata、依赖、冲突、Profile 和 canonical bytes。
3. 独立项目先运行 injector dry-run，再由用户显式 `--confirm`。
4. PoMaster 受管项目通过 governance sync 安装或升级，不直接运行 injector confirm。
5. 开发前按 stage、trigger、显式 reference 与 resolved overlays 选择上下文，并同时写入
   implement/check JSONL。

## 必须保持

- 消费项目安装集仅为 `assets/universal/** + assets/stacks/**`。
- 不安装 `assets/structure-governance.md` 或 `assets/templates/**`。
- 不写 `.trellis/spec/backend-project/**`、`.trellis/spec/guides/**`、outputs、hook 或
  Trellis runtime。
- 默认候选基线固定为 5 个短协议加 `backend:index`，并按 stage 过滤。
- 编号、canonical filename 与语义 ID 发布后只追加，不重排、不复用。
- runtime catalog 不设置 32 个协议或 14 个 Overlay 的永久上限；release tests 仍验证当前
  snapshot 恰为 32/14。
- 安装与双 context 写入默认 dry-run，确认写入必须预检、byte-exact、可回滚。

## 所有权与 PoMaster Sync

provider 与完整 backend lifecycle 在 PoMaster 中必须是 sibling components。合并时更新
manifest、Directory Lock、governance sync、ownership validator、adapter、router、aggregate
receipts 与 migration/rollback tests；不得把本仓库整体嵌套复制到 PoMaster。

详细合并契约见 [references/pomaster-merge-contract.md](references/pomaster-merge-contract.md)。
