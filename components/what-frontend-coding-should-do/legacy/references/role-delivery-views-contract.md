# Role delivery views contract（仅 v2 迁移兼容）

> Deprecated：v3 不再维护 light/full/multi-module Markdown 视图。开发前固定编译单一 `FRONTEND-IMPLEMENTATION-BRIEF.md`，开发后固定编译单一 `FRONTEND-ANATOMY.md`。本文件与 `render_frontend_delivery_views.py` 仅用于迁移期读取旧输出。

`render_frontend_delivery_views.py` 只从 `outputs/frontend/00_input` 与 `outputs/frontend/10_working` 的 JSON-compatible YAML 读取事实。Markdown 是可重建视图，不拥有独立事实，也禁止直接编辑。

## Profile 门禁

1. 先运行 `--recommend`，获得 `light / full / multi-module`、理由和预计物理文件。
2. 用户选择后运行 `--confirm-profile <profile> --confirmed-by <id> --confirmed-at <ISO-8601> --apply`。选择不同于推荐值时必须同时提供 `--override-reason`。
3. 只有 `profile_confirmation.state` 为 `confirmed/overridden` 且 `compile_authorized: true` 时才能 `--render`。
4. 不带 `--apply` 的确认和渲染均为 dry-run；不会写文件。

Profile 只改变物理拆分。`full` 生成七个角色视图；`light` 把七类语义确定性合并到四个文件；`multi-module` 生成根导航、共享视图和各模块视图。任何 profile 都不得删除产品、UI/UX、工程、后端候选契约、代码影响和 readiness 语义。

## UI/UX 与工程边界

没有外部设计 provider 时仍生成完整的功能 UI/UX 章节；缺少品牌、字体、颜色、间距或设计系统权威时标为 `gap/proposed`，不得编造。前端工程视图只引用 PoMaster 内置 `frontend-hard-spec`，不得复制代码规范或目录规范。

## 写入保护

所有文件带生成标记和来源摘要。写入前预检全部目标；目标不是生成文件时拒绝覆盖。批量写入使用同目录临时文件与回滚，避免留下半套交付物。
