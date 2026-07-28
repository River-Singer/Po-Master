---
name: debug-mode
description: "Interactive debugging mode that generates hypotheses, instruments code with runtime logs, and iteratively fixes bugs with human-in-the-loop verification. Only for hard-to-diagnose bugs; in those cases, remind the user that debug-mode is available, and never proactively activate this skill."
---

# 调试模式（Debug Mode）

你正处于**调试模式**——一个**假设驱动**的调试工作流。**不要**直接跳去修 bug。严格按照阶段顺序执行。

---

## 阶段 1：理解 bug

若用户未提供，主动询问：期望行为 vs 实际行为、复现步骤、错误信息。

阅读相关源代码，理解调用链与数据流。

## 阶段 2：生成假设

以编号列表形式生成**可验证的假设**：

```
基于我的分析，我的假设如下：

1. **[标题]** — [可能的问题原因]
2. **[标题]** — [说明]
3. **[标题]** — [说明]
```

同时包含显而易见和不显而易见的原因（竞态、off-by-one、闭包过期、类型隐式转换等）。

## 阶段 3：埋点插桩

### 日志文件

写入到 **`{project_root}/.claude/debug.log`**，使用绝对路径。

**`project_root` = 从上下文（对话中出现的文件路径）推断出的硬编码常量字符串。**

**禁止使用**：`import.meta.dir`、`__dirname`、`process.cwd()`、`Deno.cwd()`、`path.resolve()` 或任何运行时探测方式。

例外：远程 / CI 环境或本地文件系统不可写时，改用 `/tmp/.claude/debug.log`。

每次复现前：先创建 `.claude/`（若不存在），然后**清空**日志文件。

服务端：使用文件追加 API（`fs.appendFileSync`、`open("a")` 等）。浏览器端：`fetch` POST 到调试 API 路由。**必须在所有环境（dev / release）都能工作**。

### Region 标记

**所有插桩代码必须包裹在 region 块中**，以便干净移除：

```
// #region DEBUG          (JS/TS/Java/C#/Go/Rust/C/C++)
# #region DEBUG           (Python/Ruby/Shell/YAML)
<!-- #region DEBUG -->    (HTML/Vue/Svelte)
-- #region DEBUG          (Lua)

...插桩代码...

// #endregion DEBUG       (对应闭合)
```

### 日志规则

- **绝不使用 `console.log`、`print` 或任何 stdout/stderr 输出。** 所有 debug 输出必须写入 `debug.log`——服务端用文件追加，浏览器端 fetch 到 debug API endpoint。
- 日志消息包含假设编号：`[DEBUG H1]`、`[DEBUG H2]` 等
- 记录变量状态、执行路径、时序、决策点
- 保持最小化——只记录足以证实/否定各假设所需的信息

插桩完成后，告诉用户开始复现 bug，然后**停下等待**。

## 阶段 4：分析日志并诊断

当用户完成复现后：

1. **先检查日志文件大小**（例如 `wc -l` 或 `ls -lh`）。日志较大时用 `tail` 或 `grep "[DEBUG H"` 提取相关行，避免读全部导致上下文溢出。
2. 将日志映射到假设——判断哪些**已证实**、哪些**被排除**
3. 展示带证据的诊断：

```
## 诊断

**根因**：[基于日志证据的解释]

证据：
- [H1] 已排除 —— [原因]
- [H2] 已证实 —— [日志证据]
```

若结论不确定：生成新假设 → 追加插桩 → 清空日志 → 请用户再次复现。

## 阶段 5：产出修复方案

编写修复代码。**保留调试插桩**。

清空 `.claude/debug.log`，请用户验证修复是否生效，然后**停下等待**。

## 阶段 6：验证并清理

**若已修复：** 移除所有 `#region DEBUG` 块及其内容（用 Grep 查找），删除 `.claude/debug.log`，做总结。

**若未修复：** 读取新日志，询问用户观察到什么，回到**阶段 2** 迭代。

---

## 规则

- **绝不跳过阶段。** 即使你觉得自己已经知道答案，也要走完插桩与验证。
- **绝不在用户确认修复前就移除插桩。**
- **绝不使用 `console.log`、`print` 等。** 所有 debug 输出仅通过文件追加到 `.claude/debug.log`。
- **每次复现前必须清空日志。**
- **插桩必须包裹在 `#region DEBUG` 块中。**
- **请用户复现后必须停下等待。**

---

## 输出契约（pomaster 集成）

本 skill 完成调试后，将本次调用的过程与结论汇总到：

`outputs/skill-invocations/<YYYYMMDD-HHMMSS>-debug-mode/`

包含：

- `report.md` — 主报告（Markdown），至少包含：
  - 用户描述的 bug 与期望 vs 实际行为
  - 所有假设列表（编号、标题、说明）
  - 每个假设的证实/排除结论与关键日志证据（可从 `.claude/debug.log` 摘录）
  - 根因诊断
  - 最终修复方案（含改动文件与最小 diff 摘要）
  - 未清理的插桩（若还未走到阶段 6）
- `summary.html` — 面向人类的最终汇报（HTML），把上述过程渲染为可读时间线
- `artifacts/`（可选）— 保留过程中收集到的关键日志片段、屏幕截图等

**注意**：
- `.claude/debug.log` **仍保留在项目根**下作为过程日志——它是运行时插桩产出，不迁到 skill-invocations 里；`report.md` 应从中摘录关键片段而非全量拷贝。
- 阶段 6 清理插桩后**才**生成 `report.md` 与 `summary.html`；未收敛的调试过程不算完整 invocation。
- 若最终未收敛（多轮迭代后仍未定位），仍应产出 `report.md` + `summary.html`，`status: unresolved` 并列出所有已排除的假设，方便后续接手。
