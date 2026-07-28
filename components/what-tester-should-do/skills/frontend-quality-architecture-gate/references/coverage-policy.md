# 覆盖率策略

## 1. 为什么不能只看全局覆盖率

全局 80% 可能掩盖以下问题：

- 业务公式 20%，展示组件 95%；
- 行覆盖率高，但异常分支未测试；
- 测试只执行代码，没有验证业务结果；
- generated/mock 拉高或扭曲分母；
- 新增代码完全没有测试，但历史代码维持平均值。

因此必须同时检查：全局、分层、关键模块、变化代码和未覆盖风险。

## 2. 默认建议阈值

| 组 | Lines | Statements | Functions | Branches |
|---|---:|---:|---:|---:|
| critical | 90 | 90 | 85 | 85 |
| platform-api-features | 80 | 80 | 75 | 75 |
| shared | 80 | 80 | 70 | 70 |
| app-pages | 65 | 65 | 55 | 55 |
| total | 75 | 75 | 65 | 65 |
| changed | 85 | 85 | 80 | 80 |

critical 通常包括：

- 业务规则和计算；
- auth/permissions；
- API adapter、serializer、error mapping；
- 数据写入和提交；
- 金额、成本、BOM、报表口径；
- 版本冲突和权限判断。

项目已有阈值时，以项目为准。

## 3. 排除项

建议排除：

- `src/generated/**`；
- 测试、fixture、mock；
- 类型声明；
- 第三方复制代码；
- 仅导出符号的 index 文件（是否排除由项目决定）；
- 构建生成文件。

不得为了达标排除真实业务代码。

## 4. 变化覆盖率

对本次 Git diff 的可执行代码单独计算覆盖率。若工具暂不支持，至少：

1. 列出修改文件；
2. 标记新增/修改分支；
3. 映射新增测试；
4. 人工审查未覆盖 diff；
5. 遗留区执行“触碰即补测试”。

## 5. 覆盖率反模式

- 只断言组件存在；
- 只做快照，无业务断言；
- 使用过度 mock，导致真实 adapter/contract 未执行；
- 一个测试覆盖大量代码但无法定位失败；
- 为每个 getter 写低价值测试；
- 忽略异常、空值、并发和权限分支；
- 通过 `/* istanbul ignore */` 隐藏高风险路径；
- 测试依赖执行顺序和共享可变状态。

## 6. 更高等级质量

对高风险纯函数和业务规则，可选：

- 属性测试；
- 黄金样本；
- 前后端同源用例；
- 变异测试；
- 精度和舍入矩阵；
- 历史缺陷回归集。

覆盖率通过但变异测试大量存活，说明断言质量不足。

## 7. coverage-gate 脚本

```bash
node scripts/coverage-gate.mjs \
  --summary coverage/coverage-summary.json \
  --config config/quality-gate.example.json
```

脚本支持：

- total 阈值；
- 基于路径前缀的分组阈值；
- 文件不匹配任何分组时进入 total；
- 输出未达标指标并返回非零退出码。

它不计算 diff coverage；变化覆盖率应由 CI 工具或项目已有工具提供。
