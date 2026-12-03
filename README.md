# evolution-harness

面向 Coding Agent 的四阶段协作协议：Planner 将人类意图写成可验证契约，Generator 实现并自测，Evaluator 独立评估，Human Acceptance 作最终决定。

Artifacts over orchestration. 本仓库提供协议文档、方法、模板和静态示例，不提供工作流引擎或模型调度。

| 入口 | 用途 |
|---|---|
| [GO](GO.md) | 开始或续接任务 |
| [protocol.md](protocol.md) | 适用性、权限、状态、路由、有效性、证据与归档的唯一规则来源 |
| [memory.md](memory.md) | 记忆的唯一规则来源 |
| [静态 Change Memory](examples/add-health-endpoint/memory/index.md) | 两轮预实验的转折、原件与正式阶段入口 |
| [静态 Planner](examples/add-health-endpoint/planner.md) | 健康检查契约示例 |
| [静态 Generator](examples/add-health-endpoint/generator.md) | 实现与自测交接示例 |
| [静态 Evaluator](examples/add-health-endpoint/evaluator.md) | 证据复用及独立复现示例 |
| [静态 Acceptance](examples/add-health-endpoint/acceptance.md) | 工作流观察与人工决定示例 |
| [验证说明](docs/validation.md) | 一致性、路由场景与跨仓库归属检查 |

使用时将 Definition 放到目标仓库的 `evolution-harness/`，让 Agent 从 GO 开始。续接时给另一 CLI 目标仓库中 Change 的实际路径即可。模板提示文字填写后删除，空的可选栏目省略。
