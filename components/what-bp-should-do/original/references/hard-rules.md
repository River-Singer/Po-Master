# BP Blueprint v1 硬规则

1. 只拥有业务背景、证据、claim、业务语义、业务缺口、业务决定、批准/生效和权威蓝图。
2. 先确认 Background Card，再建立正式 claim 和业务模型。
3. 每个 claim/对象必须有六维状态；AI 不执行确认、批准、生效或接受跃迁。
4. 高风险业务内容无证据不生成；外部知识不得补项目事实。
5. 片段级证据必须双向追踪：发布结论有来源，输入片段有归宿或未采用原因。
6. approved baseline、candidate、gap/conflict 必须分离；稳定 ID 不得复用。
7. 冲突不得暗选一方；按 authority、版本、范围和正式裁决处理。
8. `not_applicable` 必须有证据；未提及不等于不适用。
9. 只计算 business completeness/readiness。不得声明任何跨端技术 readiness。
10. 不设计页面、路由、菜单、布局、视觉、交互或 UI 状态。
11. 不定义 API transport、代码结构/坐标、物理表或其他技术实现。
12. 外部系统只记录业务目的、责任方、交换语义、方向、时效和业务失败后果。
13. working sources 是维护事实源；只生成一份 `.trellis/spec/guides/product/BP-BLUEPRINT.md` canonical 人类 handoff。历史 `outputs/bp/BP-BLUEPRINT.md` 只作迁移识别，不得双写。
14. 只向下游发布 `30_publish/bp-blueprint.yaml` 或正式 decision delta；裸答复不是业务事实。
15. 所有变更先更新决定/claim，再计算影响闭包并发布新版本或 delta。
16. 默认 dry-run；确认写入必须原子、幂等、可回滚，并生成 receipt。
17. 不写 `.trellis/**`、PoMaster、下游 outputs 或其他组件所有权根。

## 发布自检

- [ ] blueprint authority、ID、version、hash、issuer、时间、scope 是否完整？
- [ ] 六维状态、stable IDs、semantic model 是否完整且合法？
- [ ] 每个 baseline 结论是否可追溯？每个来源片段是否有归宿？
- [ ] 候选、冲突、缺口、过期和 superseded 内容是否未混入 baseline？
- [ ] 是否只包含业务拥有的语义集合？
- [ ] 是否不存在页面/UI、API transport、代码和物理数据设计？
- [ ] 是否只生成一个人类 handoff，且与机器源 digest 一致？
- [ ] delta/receipt 是否绑定 authority、base hash/version、affected IDs 和批准记录？
