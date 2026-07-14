<div align="center">

# PoMaster

**面向企业产品研发的 AI 交付编排 Skill**

从 BP 业务调研与产品蓝图出发，连接前端工程治理、企业 Web 开发、产品解剖文档、前后端协作，以及开发完成后的持续知识维护。

`BP / Blueprint → Governance → Frontend Delivery → Anatomy → Backend Handoff → Maintenance`

</div>

> PoMaster 不是把所有规范拼成一个巨大 Prompt。它是一个有固定组件、输出所有权、加载顺序和停止条件的薄编排层：需要哪个能力，就完整加载对应组件，并在交付前维护受影响的长期知识。

## 目录

- [项目简介](#项目简介)
- [核心能力](#核心能力)
- [组件状态](#组件状态)
- [工作方式](#工作方式)
- [项目目录](#项目目录)
- [快速开始](#快速开始)
- [典型使用场景](#典型使用场景)
- [前端解剖手册](#前端解剖手册)
- [前端规范治理](#前端规范治理)
- [开发完成后的维护流程](#开发完成后的维护流程)
- [维护与发布 PoMaster](#维护与发布-pomaster)
- [验证与测试](#验证与测试)
- [重要边界](#重要边界)
- [常见问题](#常见问题)

## 项目简介

PoMaster 解决的不是某一个孤立的编码动作，而是企业研发过程中经常断裂的整条信息链：

1. BP、访谈纪要或产品蓝图如何转化为可追溯的产品事实。
2. 产品事实如何变成能够实施和验收的企业 Web 前端切片。
3. 前端代码如何受到稳定、可执行的 hard spec 约束。
4. 已实现的产品能力如何沉淀为人类开发者也能快速接手的前端解剖手册。
5. 前端需要后端支持时，如何交付字段、状态、确认项和集成场景，而不是口头同步。
6. 功能迭代、重构或修复之后，如何在关闭 Trellis 任务前回顾并维护长期文档。

PoMaster 可以用于新项目初始化，也可以贯穿已有项目的功能开发、维护、重构和交接。它不会修改或劫持 Trellis 的运行时，而是与 Trellis 的原生任务、spec 更新、提交和 finish-work 流程协作。

### PoMaster 是什么，不是什么

| 是 | 不是 |
| --- | --- |
| 五个固定研发组件的路由器与边界管理器 | 把五套 Skill 内容复制进一个超长提示词 |
| BP、前端解剖、handoff 和索引文档的持续维护协议 | 只运行一次的脚手架或初始化器 |
| hard spec 的安全安装与治理适配层 | 绕过原始 frontend-hard-spec 的替代实现 |
| Trellis 原生流程之前的知识维护阶段 | 对 `trellis-finish-work` 或 `trellis-update-spec` 的魔改 |
| 基于证据、状态和所有权的交付编排 | 用代码现状或 AI 推测冒充产品事实 |

## 核心能力

### 1. 理解 BP 与产品蓝图

- 完整加载内置的 `what-bp-should-do` 原始 Skill。
- 从调研、访谈、纪要和蓝图中提取证据、原子 claim、业务规则与待确认问题。
- 保留来源、状态和可追溯关系，不把推测提升为业务事实。
- 将 BP 成果维护到消费者项目的 `outputs/bp/**`。

### 2. 企业 Web 前端交付

- 将产品事实整理为可实施、可验收的功能切片。
- 区分产品意图、API 契约、设计证据、代码事实、运行时观察和测试结果。
- 对权限、异常、状态、空态、边界条件和验收条件执行缺口检查。
- UI/UX provider 是可选能力；没有 `ui-ux-pro-max` 时，非设计类工作仍可继续。

### 3. 前端代码规范治理

- 原封不动地内置 frontend-hard-spec 的 universal 协议。
- 通过 staging 和三方 hash 比较安全安装到 `.trellis/spec/frontend/`。
- 默认 dry-run，只有显式 `--confirm` 才会写入。
- 发现项目侧基线漂移时 fail closed，不静默覆盖本地变更。
- 项目特有规则与通用基线分层维护，避免后续升级互相覆盖。

### 4. 前端产品解剖手册

- 使用模块化 sidecar 文件维护产品、角色、旅程、路由、API、代码、测试和运行时事实。
- 稳定编译成单一、自包含的 `outputs/FRONTEND-ANATOMY.md`。
- 手册描述“这个前端产品是什么、如何操作、如何组成、目前实现到哪里”，不承载代码规范。
- 目标是让下一位人类开发者仅凭手册和仓库即可快速开始维护。

### 5. 前后端交付

- 前端只维护 `outputs/handoffs/frontend-to-backend/**`。
- 输出字段映射、确认项、集成场景和 handoff 正文。
- proposal、mock 或推测不能冒充已确认的后端契约。
- 同一契约只保留一个权威 owner，PoMaster 不生成第三份平行 API 真相。

### 6. 开发后的知识维护

- 基于当前 Trellis task、明确的 diff/review range 和真实输出执行回顾。
- 只更新本次变更影响的 BP、anatomy、handoff、导航索引和稳定 ID。
- 使用 component receipt 记录加载状态、决定、检查范围、验证和阻塞项。
- 将代码规范更新留给 Trellis 原生 `trellis-update-spec`。

## 组件状态

PoMaster 的组件槽位和顺序固定，由 [`components.lock.yaml`](pomaster/manifests/components.lock.yaml) 锁定。

| 组件 | 当前状态 | 主要职责 | 主要输出 |
| --- | --- | --- | --- |
| `frontend-hard-spec` | 已内置 | 通用前端硬约束与安全治理同步 | `.trellis/spec/frontend/` 中受管的 universal baseline |
| `backend-hard-spec` | 占位 | 未来后端通用硬约束 | 当前不具有写入权限 |
| `what-bp-should-do` | 已内置 | BP 调研、证据、业务知识和产品蓝图 | `outputs/bp/**` |
| `what-frontend-coding-should-do` | 已启用 | 企业 Web 前端交付、解剖手册和前端到后端 handoff | `outputs/frontend-anatomy/**`、`outputs/FRONTEND-ANATOMY.md`、`outputs/handoffs/frontend-to-backend/**` |
| `what-backend-coding-should-do` | 占位 | 未来后端开发和后端解剖能力 | 当前不具有写入权限 |

占位组件只是保留未来的目录、路由和输出边界，不代表相关能力已经实现。

## 工作方式

```mermaid
flowchart LR
    A["Trellis 当前任务<br/>选定 spec + diff"] --> P["PoMaster<br/>路由、状态与所有权检查"]

    P --> BP["what-bp-should-do"]
    P --> FG["frontend-hard-spec"]
    P --> FE["what-frontend-coding-should-do"]
    P -. 占位 .-> BG["backend-hard-spec"]
    P -. 占位 .-> BE["what-backend-coding-should-do"]

    UI["可选 UI/UX Provider"] -. 设计证据 .-> FE

    BP --> BPO["outputs/bp/**"]
    FG --> SPEC[".trellis/spec/frontend/**"]
    FE --> SIDE["outputs/frontend-anatomy/**"]
    SIDE --> MANUAL["FRONTEND-ANATOMY.md"]
    FE --> HANDOFF["frontend-to-backend handoff"]

    BPO --> M["PoMaster maintain"]
    MANUAL --> M
    HANDOFF --> M
    M --> US["trellis-update-spec"]
    US --> C["Commit"]
    C --> F["trellis-finish-work"]
```

PoMaster 只读取当前任务需要的 Trellis 上下文，不要求一次性加载 `.trellis/` 下的所有文档。

## 项目目录

### 仓库根目录

```text
po-master/
├─ README.md                       # 面向使用者和维护者的项目说明
├─ AGENTS.md                       # 本项目的 Agent 协作说明
├─ pomaster/                       # 唯一权威、可编辑的 PoMaster 源
├─ .agents/skills/pomaster/        # 由发布脚本生成的发现副本，禁止手工修改
├─ .trellis/                       # Trellis workflow、spec、tasks 与 workspace
├─ .claude/                        # Claude 平台的 Trellis 辅助入口
├─ .codex/                         # Codex 项目配置或自定义 Agent
├─ .cursor/                        # Cursor 平台的 Trellis 辅助入口
├─ .qoder/                         # Qoder 平台的 Trellis 辅助入口
└─ doc/frontend-hard-spec-main/    # frontend-hard-spec 的导入源快照
```

### PoMaster 权威包

```text
pomaster/
├─ SKILL.md                        # 总入口、路由协议和目录锁
├─ agents/openai.yaml              # Skill 的界面元数据
├─ manifests/
│  └─ components.lock.yaml        # 组件、来源 hash、输出所有权和结构锁
├─ adapters/                       # 对原始组件施加的 PoMaster 边界适配
├─ references/                     # 组件、维护、发布、升级和所有权契约
├─ scripts/                        # 校验、同步、治理、发布和 receipt 聚合工具
├─ tests/                          # contract 与 integration 测试
└─ components/
   ├─ frontend-hard-spec/          # 不可直接修改的 frontend-hard-spec 原文快照
   ├─ backend-hard-spec/           # 后端 hard spec 占位
   ├─ what-bp-should-do/
   │  ├─ original/                 # 不可直接修改的 BP Skill 原文快照
   │  └─ external/                 # BP Skill 明示依赖的扩展材料
   ├─ what-frontend-coding-should-do/
   │  ├─ SKILL.md
   │  ├─ references/
   │  ├─ assets/
   │  │  ├─ frontend-anatomy/      # sidecar 初始模板
   │  │  └─ frontend-to-backend/   # handoff 初始模板
   │  └─ scripts/                  # scan、update、render、validate
   └─ what-backend-coding-should-do/
      └─ SKILL.md                  # 后端交付占位
```

### 消费者项目的输出

PoMaster 在业务项目中使用时，长期文档按所有权写入以下位置：

```text
<consumer-project>/
├─ .trellis/spec/frontend/                # frontend-hard-spec 受管基线
├─ outputs/
│  ├─ bp/                                 # BP 业务调研和产品知识
│  ├─ frontend-anatomy/                   # 可维护的模块化 sidecar 源
│  ├─ FRONTEND-ANATOMY.md                 # 编译生成的自包含前端解剖手册
│  ├─ handoffs/
│  │  ├─ frontend-to-backend/             # 前端交给后端的协作包
│  │  └─ index.yaml
│  ├─ INDEX.md
│  ├─ DECISION-INDEX.md
│  └─ traceability/index.yaml
└─ .trellis/tasks/<task>/delivery/pomaster/ # 当前任务的证据、receipt 与聚合结果
```

## 快速开始

### 环境要求

- Python 3.10 或更高版本。
- 脚本只依赖 Python 标准库；`.yaml` 使用 JSON-compatible 子集。
- 推荐在 Trellis 管理的项目中使用，以获得 task、spec、检查和 finish-work 生命周期。
- 使用支持项目级 Skill 发现的 AI 编码工具；本项目默认发布到 `.agents/skills/pomaster/`。

### 1. 验证当前 PoMaster 源

在 PowerShell 中运行：

```powershell
Set-Location "D:\Vscode Documents\po-master"
python .\pomaster\scripts\verify_directory_lock.py
python .\pomaster\scripts\validate_output_ownership.py
```

如果 manifest 中记录的外部导入源在当前机器上仍可访问，可以额外校验来源快照：

```powershell
python .\pomaster\scripts\verify_directory_lock.py --check-sources
```

运行时不依赖这些外部导入源；绝对路径只用于同步来源的 provenance 审计。

### 2. 发布到当前仓库

发布脚本默认从 `pomaster/` 发布到当前仓库的 `.agents/skills/pomaster/`。第一次运行只展示 diff：

```powershell
python .\pomaster\scripts\publish_skill.py
```

确认后执行原子发布，并验证源与发布副本一致：

```powershell
python .\pomaster\scripts\publish_skill.py --confirm
python .\pomaster\scripts\publish_skill.py --verify-only
```

### 3. 发布到另一个项目

```powershell
$consumer = "D:\path\to\your-project"

# Dry-run：只显示将要发生的变化
python .\pomaster\scripts\publish_skill.py `
  --destination "$consumer\.agents\skills\pomaster"

# 确认后原子替换目标副本
python .\pomaster\scripts\publish_skill.py `
  --destination "$consumer\.agents\skills\pomaster" `
  --confirm

# 发布后完整性比对
python .\pomaster\scripts\publish_skill.py `
  --destination "$consumer\.agents\skills\pomaster" `
  --verify-only
```

不要把 `pomaster/` 直接复制后再手工改动目标文件。发布脚本会先 staging、校验和 hash 比对，失败时恢复旧版本。

### 4. 在 Agent 中调用

打开消费者项目后，可以直接描述任务并指定 PoMaster：

```text
使用 $pomaster，根据当前 Trellis task 和产品蓝图完成这个企业 Web 功能。
先检查产品、权限、API、设计和验收缺口，再开始实现。
```

只做收尾维护时：

```text
使用 $pomaster maintain，基于当前 task 和本次 diff，检查并维护受影响的
BP、FRONTEND-ANATOMY、frontend-to-backend handoff 与索引文档。
没有变化的文档不要重写，并输出五个组件的 maintenance receipt。
```

`pomaster maintain` 是 Agent 工作流指令，不是一个 Python 可执行命令。

## 典型使用场景

### 从 BP 或产品蓝图开始新功能

```text
使用 $pomaster 处理当前任务：
1. 完整读取适用的 BP 证据和产品蓝图；
2. 输出待确认事实、冲突和阻塞项；
3. 编译企业 Web 前端实施切片；
4. 应用 frontend-hard-spec；
5. 实现并验证功能；
6. 更新前端解剖和需要交给后端的文档；
7. 在关闭任务前执行 maintain。
```

### 维护已有前端功能

```text
使用 $pomaster 维护这个已有企业 Web 功能。
以当前 task、相关 spec、代码 diff 和运行验证为证据，
不要把现有代码自动当成产品真相；只更新受影响的 anatomy 稳定 ID。
```

### 只准备前端到后端的交付

```text
使用 $pomaster 为当前功能维护 frontend-to-backend handoff。
明确 proposal 与 confirmed 的边界，输出字段映射、确认项和集成场景，
不要虚构 endpoint、字段或后端承诺。
```

### 没有 UI/UX Provider

```text
使用 $pomaster 继续处理仓库事实扫描、anatomy 维护和 API handoff。
对于确实依赖设计决策的部分记录 gap；不要因为 ui-ux-pro-max 不可用而阻塞无关工作。
```

## 前端解剖手册

### 为什么采用 sidecar + 编译产物

直接维护一个超长 Markdown 容易产生重复、冲突、漏改和不稳定 diff。PoMaster 将可维护事实拆分到 `outputs/frontend-anatomy/**`，再确定性编译为 `outputs/FRONTEND-ANATOMY.md`：

- sidecar 适合按稳定 ID 增量合并和验证；
- 单一 Markdown 适合人类阅读、交接和快速上手；
- 相同输入会生成相同字节，不会制造无意义改动；
- 生成失败时保留上一份有效手册；
- 删除必须显式声明，不能根据一次不完整扫描自动推断。

### 推荐操作顺序

以下命令从消费者项目根目录运行。示例假设 PoMaster 已发布到 `.agents/skills/pomaster/`：

```powershell
Set-Location "D:\path\to\your-project"
$frontend = ".\.agents\skills\pomaster\components\what-frontend-coding-should-do"

# 1. 扫描代码事实，生成待人工/Agent 审查的 candidate patch
python "$frontend\scripts\scan_frontend_facts.py" `
  --project-root . `
  --output ".\.trellis\tasks\07-14-example\delivery\pomaster\frontend-candidate.json"

# 2. 预览 sidecar 初始化，不写入
python "$frontend\scripts\update_anatomy_sources.py" --project-root . --init

# 3. 确认初始化
python "$frontend\scripts\update_anatomy_sources.py" --project-root . --init --confirm

# 4. 审查 candidate，补充产品/API/设计权威来源后再合并
python "$frontend\scripts\update_anatomy_sources.py" `
  --project-root . `
  --patch ".\.trellis\tasks\07-14-example\delivery\pomaster\frontend-candidate.json" `
  --confirm

# 5. 编译自包含手册
python "$frontend\scripts\render_frontend_anatomy.py" --project-root .

# 6. 验证 sidecar 与生成文件一致
python "$frontend\scripts\validate_frontend_anatomy.py" `
  --project-root . `
  --check-generated
```

扫描结果只能证明“仓库当前观察到了什么”。在提升为产品事实前，必须补充或关联产品、API、设计、运行时或人工确认来源。

### 手册不应该包含什么

`FRONTEND-ANATOMY.md` 不应复制：

- 代码风格、目录命名或组件规范；
- frontend-hard-spec 的协议正文；
- 团队通用工程守则；
- 无法追溯来源的产品推断；
- 看似真实但未经确认的 API endpoint、字段和权限结论。

这些规范分别属于 `.trellis/spec/**`、frontend-hard-spec 或其他权威来源。

## 前端规范治理

在消费者项目中安全安装或更新 frontend-hard-spec：

```powershell
Set-Location "D:\Vscode Documents\po-master"
$consumer = "D:\path\to\your-project"

# Dry-run：在 staging 中执行原始 injector，并做漂移检查
python .\pomaster\scripts\governance_sync.py --project-root $consumer

# 显式确认后才更新真实项目
python .\pomaster\scripts\governance_sync.py --project-root $consumer --confirm
```

治理同步会：

1. 在临时项目中运行内置 frontend-hard-spec 的原始 `inject.py`。
2. 比较 last-installed、current 和 incoming 三方 hash。
3. 只管理 universal baseline 文件，不占有整个 `.trellis/spec/frontend/**`。
4. 保留项目 overlay；检测到基线本地漂移时停止而不是覆盖。
5. 在 `.trellis/spec/frontend/.pomaster-baseline.json` 记录已安装状态。

## 开发完成后的维护流程

PoMaster 管理的任务在 Trellis Phase 3.4 提交之前，按以下顺序收尾：

```text
$pomaster maintain
→ trellis-update-spec
→ Trellis Phase 3.4 commit
→ trellis-finish-work
```

职责分工：

| 阶段 | 负责内容 |
| --- | --- |
| `$pomaster maintain` | BP、前端解剖、handoff、导航索引和 component receipt |
| `trellis-update-spec` | `.trellis/spec/**` 中可长期执行的代码规则与契约 |
| commit | 固化已经通过门禁的代码和文档变化 |
| `trellis-finish-work` | 使用 Trellis 原生能力完成会话归档和结束检查 |

PoMaster 不修改、包装或 hook Trellis 的这些内置能力。绕过 PoMaster 开始的任务，如果本次变更影响非 spec 长期文档，也应在关闭前显式调用 `$pomaster maintain`。

## 维护与发布 PoMaster

### 权威源与发布副本

- `pomaster/**`：唯一可以编辑的权威源。
- `.agents/skills/pomaster/**`：发布生成的完整快照，只读。
- `doc/frontend-hard-spec-main/**`：导入源，不是运行时回跳依赖。

修改 PoMaster 时，只改 `pomaster/`，验证通过后使用 `publish_skill.py` 整体重发。

### 不可变 vendor zone

以下区域由 byte-level hash 锁定：

- `pomaster/components/frontend-hard-spec/**`
- `pomaster/components/what-bp-should-do/original/**`
- `pomaster/components/what-bp-should-do/external/**`

不要在这些目录中单文件修补、格式化或转换换行符。需要升级时使用受控同步：

```powershell
# 默认 dry-run
python .\pomaster\scripts\sync_component.py `
  frontend-hard-spec `
  --zone original `
  --source "D:\path\to\frontend-hard-spec"

# 确认后以完整 zone 为单位事务替换并更新 lock
python .\pomaster\scripts\sync_component.py `
  frontend-hard-spec `
  --zone original `
  --source "D:\path\to\frontend-hard-spec" `
  --confirm
```

PoMaster 自身的优化应写入 `adapters/**`、`references/**`、根级脚本或自有组件，不应改写原始 Skill。

## 验证与测试

在仓库根目录运行：

```powershell
Set-Location "D:\Vscode Documents\po-master"

# 目录锁、组件顺序、vendor hash、placeholder 和输出所有权
python .\pomaster\scripts\verify_directory_lock.py

# 外部来源仍可访问时，进一步进行来源一致性验证
python .\pomaster\scripts\verify_directory_lock.py --check-sources

# 输出所有权冲突检查
python .\pomaster\scripts\validate_output_ownership.py

# 完整 contract + integration 测试
python -m unittest discover -s .\pomaster\tests -v

# 发布副本一致性
python .\pomaster\scripts\publish_skill.py --verify-only
```

查看任意目录的逐文件与整树 SHA-256：

```powershell
python .\pomaster\scripts\hash_component_tree.py `
  .\pomaster\components\frontend-hard-spec `
  --compact
```

测试覆盖的关键行为包括：

- vendor 单文件漂移与缺失文件检测；
- 输出所有权和 placeholder 越权检测；
- anatomy 初始化、增量合并、稳定 ID、生成一致性与失败保护；
- governance sync 的 dry-run、三方 hash、overlay 保留和回滚；
- component sync 与 publish 的 staging、事务替换和失败恢复。

## 重要边界

1. **不要直接编辑 `.agents/skills/pomaster/`。** 下一次发布会整体替换它。
2. **不要在 vendor zone 内写 PoMaster 优化。** 原文和适配层必须分离。
3. **不要把代码事实当作产品真相。** 代码只证明当前仓库状态。
4. **不要直接编辑 `FRONTEND-ANATOMY.md`。** 修改 sidecar 后重新 render。
5. **不要把代码规范写入产品解剖手册。** 规范进入适用的 spec 或治理 provider。
6. **不要让 proposal 或 mock 通过 Backend Ready。** 缺少 owner、版本或确认时保持 gap。
7. **不要让缺失的 UI/UX provider 阻塞无关工作。** 只阻塞真正依赖设计决定的部分。
8. **不要赋予 placeholder 实际写入权限。** backend 两个槽位当前只声明未来边界。
9. **不要修改 Trellis runtime。** PoMaster 与原生 Trellis 生命周期协作，而不是 fork 它。
10. **默认 dry-run。** 发布、治理同步和 vendor 升级都需要显式确认。

## 常见问题

### PoMaster 只是项目初始化工具吗？

不是。初始化只是其中一个场景。功能新增、已有功能变化、bug 修复、重构、API 变化和交付前维护都属于 PoMaster 的使用范围。

### `FRONTEND-ANATOMY.md` 和 frontend-hard-spec 是否重复？

不重复。frontend-hard-spec 说明代码“必须怎样写”；前端解剖手册说明产品“是什么、如何操作、有哪些角色与旅程、路由/API/代码/测试目前如何对应”。两者的读者、内容和所有权不同。

### 为什么同时存在 `pomaster/` 和 `.agents/skills/pomaster/`？

前者是可维护的权威源，后者是供 Agent 发现和加载的发布快照。分离后可以做 staging、完整性校验、原子替换和失败回滚，也能避免 Agent 修改生成副本后丢失变更。

### 为什么不自动修改 `trellis-finish-work`？

PoMaster 的原则是不 fork 或魔改 Trellis，因此 Trellis 可以持续升级。PoMaster 在自己的工作流中规定 closeout 顺序；非 PoMaster 启动的任务需要在必要时显式调用 `$pomaster maintain`。

### ui-ux-pro-max 是必需依赖吗？

不是。它只是一个可选设计 provider。项目设计系统、已有原型、人工输入或其他 provider 都可以提供设计证据；没有 provider 时记录真正的设计 gap 即可。

### 后端能力现在可以使用吗？

目前 `backend-hard-spec` 和 `what-backend-coding-should-do` 都是占位组件。PoMaster 已锁定它们未来的目录和输出边界，但不会假装已经具备后端规范或后端开发能力。

### 移动外部原始 Skill 后会影响运行吗？

不会。PoMaster 运行时使用内置快照，不回跳外部源。外部绝对路径只用于来源审计和受控升级；路径移动后，`--check-sources` 会提示 provenance 不可用，应通过受控同步流程重新确认来源，而不是手改 vendor 文件。

---

PoMaster 的目标不是生成更多文档，而是让产品事实、工程约束、代码实现和交付知识始终能够相互解释，并让下一位接手的人能够从一套稳定、可追溯的材料继续工作。
