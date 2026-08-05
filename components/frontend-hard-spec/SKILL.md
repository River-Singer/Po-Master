---
name: frontend-hard-spec
description: 把自包含、框架无关的前端通用协议库初始注入到目标项目的 .trellis/spec/frontend/，并在开发前按任务选择 semantic ID，通过 Trellis 原生 task.py add-context 编排 implement/check 上下文。注入后 .trellis/spec/frontend/ 是项目自己的可写 spec 目录，项目通过就地编辑编号协议文件维护自己的 spec；本 Skill 只负责初始化与补齐缺失协议文件，默认不覆盖已存在文件，不加锁、不修改 Trellis 本体。默认 dry-run，显式 --confirm 才写入。
---

# 通用前端硬约束

本 Skill 内置 `assets/universal/` 协议目录。当前目录由 `index.md` 与 45 个 append-only 编号协议组成；数量不是运行时常量，脚本始终从索引和实际文件校验目录。

## 职责边界

负责：

- 把通用协议库**初始注入**到 `<project>/.trellis/spec/frontend/`，并在重跑时刷新这些 provider 协议文件。
- 从 `index.md` 解析默认基线、任务追加矩阵与 semantic ID。
- 使用 Trellis 原生 `task.py add-context`，把默认基线和本次任务命中的协议加入当前 task 的 `implement.jsonl`、`check.jsonl`。
- 注入和上下文编排均先 dry-run；只有 `--confirm` 才写入。
- 注入前校验索引、编号、文件名、UTF-8/LF、固定 12 章节和默认基线引用，发现漂移即拒绝继续。

不负责：

- 不修改 Trellis 脚本、hook、命令或配置。
- 不生成项目技术选型、目录、字段、页面、接口、阈值等项目事实——这些由项目**就地写进 `.trellis/spec/frontend/` 对应的编号协议文件**（见下方「维护规则」）。
- 不把特定框架、行业、组织或单一项目规则提升为 universal。
- 不主动删除、重编号或重命名已发布协议；需要废弃时保留 semantic ID 并提供迁移策略。
- **不锁定 `.trellis/spec/frontend/`**：不写 `.provider-lock.json`，不做不可变基线校验，不删除或拒绝项目自行新增的 spec 文件。

## 维护规则（最重要）

`.trellis/spec/frontend/` 是**项目自己的可写 spec 目录**，45 个编号协议就是本项目的 spec 正文。

**维护 spec 时 MUST 就地编辑对应编号协议文件，MUST NOT 新建文件。**

- 有新规则、新约定、新项目事实 → **打开 `index.md` 的「主题 → 协议」路由表**，找到主题对应的编号协议，把规则写进那个文件的 `MUST` / `MUST NOT` / `SHOULD` / `Contract` / `Checklist` 章节。
- 例如：状态管理规则进 `18-state-management-protocol.md`；金额精度进 `13-monetary-precision-protocol.md`；权限进 `17-permission-protocol.md`；表单进 `28-form-protocol.md`。
- **禁止**为了"避免改 provider 正文"而新建 `xxx-project.md`、`project-conventions.md`、`我的规则.md` 之类的文件。那会让 spec 散落成两套，任务上下文注入矩阵也命中不到。
- 只有当一条规则**在现有 45 个协议里找不到任何归属主题**时，才允许新增文件；此时必须同时在 `index.md` 协议地图追加条目，保持双向索引完整。

就地编辑是**安全**的：

- 重跑注入（或 PoMaster re-seed）**默认只补齐缺失文件，不覆盖任何已存在的协议文件**，你的就地维护不会丢。
- `--verify-installed` 把就地编辑过的文件报告为 `project_edited_files`，不判为错误。
- 只有显式加 `--refresh-protocols` 才会用 provider 字节覆盖——这个动作会丢弃就地维护，只在你确实想回到 provider 版本时用。

## 使用顺序

### 1. 初始注入或刷新通用协议

在独立使用本 Skill 时：

```bash
python <inject.py绝对路径> --project-root <项目绝对路径> --dry-run
python <inject.py绝对路径> --project-root <项目绝对路径> --confirm
```

重跑**只补齐缺失的协议文件，不覆盖任何已存在文件**，你的就地维护和项目新增文件都会保留。要强制回到 provider 字节，显式加 `--refresh-protocols`（会丢弃就地维护）。已有项目若由 PoMaster 管理，可使用 PoMaster 的 `governance_sync.py` 完成同样的非破坏性 seed。

### 2. 开发前编排当前 Trellis task

先完整读取已安装的 `.trellis/spec/frontend/index.md`，从“默认注入基线”与“按任务追加注入”取并集，以 semantic ID 记录选择理由，再预演：

```bash
python <inject.py绝对路径> \
  --project-root <项目绝对路径> \
  --curate-task <Trellis任务目录> \
  --protocol universal:data-model-protocol \
  --protocol universal:testing-protocol \
  --context-mode both \
  --dry-run
```

确认清单后把同一命令改为 `--confirm`。脚本调用项目现有的 `.trellis/scripts/task.py add-context` 和 `validate`，不改造 Trellis。

如果只需实现或检查上下文，使用 `--context-mode implement` 或 `--context-mode check`。重复运行必须幂等。

## legacy compatibility catalog

注入时仍会向 `.trellis/spec/spec-manifest.jsonl` 追加缺失的默认基线行，仅为历史项目或自定义 hook 兼容。标准 Trellis 不读取该文件完成任务上下文注入，不能把它当作主加载路径。

## Universal 准入规则

新增规则必须同时满足：

1. 对多数企业 Web 前端成立，且不依赖框架、目录或业务域。
2. 能写成可审查的 MUST / MUST NOT / SHOULD 和验证证据。
3. 有浏览器标准、权威安全指南、官方工具文档或跨项目复盘证据支持。
4. 不适合只作为单个项目的规则留在项目 spec 里。
5. 明确唯一责任协议，避免同一规则在多文件中形成冲突来源。

新增协议只追加新编号、文件名和 semantic ID，并同步 `index.md` 的协议地图、任务矩阵、重复责任边界与必要基线。优先级 P0/P1/P2 与编号无关。

## 固定协议结构

每个编号协议必须按以下顺序保留全部章节：

```text
Scope · Non-Scope · Terms · MUST · MUST NOT · SHOULD · Contract ·
Checklist · Examples · Anti-patterns · Ownership · Change Policy
```

## 冲突与维护

- 通用协议是 provider 播种的起始集；项目规则与项目学习**就地写进对应编号协议文件**，不另开文件。
- 项目规则可以收紧或具体化通用规则，不得静默削弱安全、隐私、正确性和可访问性底线。
- 发现冲突时停止临场实现，记录通用条款、项目事实、影响、Owner 和裁决。
- `trellis-update-spec` 维护项目 spec：**就地编辑 `.trellis/spec/frontend/` 的编号协议文件**，不新建平行文件。通用协议起始集的升级走本 Skill 或 PoMaster 的非破坏性 seed。

## 安全规则

- 默认 dry-run；`--confirm` 与 `--dry-run` 同时出现时仍只有 `--confirm` 产生写入。
- 注入只写 `.trellis/spec/frontend/` 下的 provider 协议文件与兼容 catalog；任务编排只通过 Trellis 原生命令写选定 task 的 implement/check context。
- 项目根解析到文件系统根、项目根为符号链接、目录结构或编码校验失败时拒绝执行。
- 不删除、不覆盖、不拒绝项目在 `.trellis/spec/frontend/` 内新增的 spec 文件。
