# GO

这是 evolution-harness 的统一入口。不要在这里复制完整协议或阶段细节。

1. 读取 `protocol.md`。
2. 确认包含业务代码的目标项目根目录；Harness Definition 应位于该目录的 `evolution-harness/`。
3. 按 `protocol.md` 的适用性门槛判断是否需要 Harness；轻量操作直接执行，不创建或续接 Change Artifact。
4. 检查项目根目录的 `.evo-specs/` 是否存在。不要在没有真实 Change 时预建它。
5. 判断用户要创建新 Change，还是继续 `.evo-specs/changes/` 中的已有 Change。`changes/archive/` 中的 Change 是终态，不得续跑；相关新需求创建新 Change。
6. 确认稳定的 `change-id`；一个 Change 只表达一个独立人类意图。
7. 对新 Change，按需创建 `.evo-specs/changes/<change-id>/planner.md`；不要预生成其他 Artifact 或空目录。
8. 对已有 Change，根据 canonical Artifact 是否存在、frontmatter 状态与 Planner revision 推导当前阶段；不要创建第二份状态。
9. 只读取当前阶段对应的 `stages/planner.md`、`stages/generator.md`、`stages/evaluator.md` 或 `stages/acceptance.md`，然后继续执行。
10. `.evo-specs/memory/` 与 change-local memory 均按需读取，不要每次全量灌入 context。

普通业务 Change 不得修改 `evolution-harness/`。如需改变协议，必须明确作为 Harness maintenance 处理。
