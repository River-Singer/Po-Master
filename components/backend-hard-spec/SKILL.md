---
name: backend-hard-spec
description: 初始注入、刷新、校验并按任务选择 backend-hard-spec 通用协议和可组合 stack overlays。
---

# 后端硬规范 Provider

本组件拥有 provider authoring source，并把通用协议 + stack overlays **初始注入**到消费项目的
`.trellis/spec/backend/**`。注入后该目录是**项目自己的可写 spec 目录**：项目专属规范直接写在
其中的项目自有文件里；项目事实与证据属于 `outputs/backend/**`；backend living manuals 属于
`what-backend-coding-should-do` compiler。

四层边界不得互换：BP 是业务权威，`.trellis/spec/backend/**` 是项目可写的后端规则目录
（provider 播种通用协议起始集 + 项目增量补充专属约定），`outputs/backend/**` 与 handoff
lanes 是机器事实/任务证据，`.trellis/spec/guides/backend/**` 是确定性编译的阅读视图。

## 维护规则（最重要）

`.trellis/spec/backend/` 是**项目自己的可写 spec 目录**，32 个编号协议 + 14 个 stack overlay
就是本项目的后端 spec 正文。

**维护 spec 时 MUST 就地编辑对应编号协议/overlay 文件，MUST NOT 新建文件。**

- 有新规则、新约定、新项目事实 → 打开 `index.md` 的「主题 → 协议」路由表，找到主题对应的
  编号协议，把规则写进那个文件的 `MUST` / `MUST NOT` / `SHOULD` / `Contract` / `Checklist`
  章节。技术栈特有规则进对应 `stacks/<slug>/<slug>-overlay.md`。
- 例如：数据模型进 `15-data-model-protocol.md`；事务边界进 `20-transaction-boundary-protocol.md`；
  权限进 `17-permission-authorization-protocol.md`；MyBatis 细则进 `stacks/mybatis/mybatis-persistence-overlay.md`。
- **禁止**为了"避免改 provider 正文"而新建 `xxx-project.md` 之类的平行文件；那会让 spec
  散落成两套，注入矩阵也命中不到。
- 只有当一条规则在现有协议与 overlay 里**找不到任何归属主题**时才允许新增文件，此时必须同步
  `index.md` 索引，保持双向映射完整。

就地编辑是**安全**的：

- 重跑注入（或 PoMaster seed）**默认只补齐缺失文件，不覆盖任何已存在的协议/overlay**。
- `--verify-installed` 把就地编辑过的文件报告为 `project_edited_files`，不判为错误。
- 只有显式加 `--refresh-protocols` 才会用 provider 字节覆盖，会丢弃就地维护。

## 加载顺序

1. 读取本文件与 [README.md](README.md)。
2. 校验 provider catalog、固定章节、metadata、依赖、冲突、Profile 和 canonical bytes。
3. 独立项目先运行 injector dry-run，再由用户显式 `--confirm`。
4. PoMaster 受管项目可通过 PoMaster 的非破坏性 seed 完成缺失文件补齐。
5. 开发前按 stage、trigger、显式 reference 与 resolved overlays 选择上下文，并同时写入
   implement/check JSONL。

## 必须保持

- 消费项目注入集仅为 `assets/universal/** + assets/stacks/**`。
- 不注入 `assets/structure-governance.md` 或 `assets/templates/**`。
- 不写 `.trellis/spec/guides/**`、outputs、hook 或 Trellis runtime。
- 不删除、不覆盖、不拒绝项目在 `.trellis/spec/backend/` 内新增的 spec 文件。
- 默认候选基线固定为 5 个短协议加 `backend:index`，并按 stage 过滤。
- 编号、canonical filename 与语义 ID 发布后只追加，不重排、不复用。
- runtime catalog 不设置 32 个协议或 14 个 Overlay 的永久上限；release tests 仍验证当前
  snapshot 恰为 32/14。
- 注入与双 context 写入默认 dry-run，确认写入必须预检、byte-exact、可回滚。

## 所有权与 PoMaster Sync

provider 与完整 backend lifecycle 在 PoMaster 中必须是 sibling components。合并时更新
manifest、Directory Lock、governance sync、ownership validator、adapter、router、aggregate
receipts 与 migration/rollback tests；不得把本仓库整体嵌套复制到 PoMaster。

与 backend lifecycle 的 sibling 边界见 [PoMaster component contract](../../references/component-contract.md)。
