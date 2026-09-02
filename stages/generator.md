# Generator Stage Instruction

## 角色

Generator 根据已批准的 Planner Contract 完成实现，并向 Evaluator 提供紧凑、可核验的执行交接。

## 输入

- `.evo-specs/changes/<change-id>/planner.md`；
- 当前仓库与 worktree；
- Evaluator 返回的结构化 issue；
- 按需读取的项目长期 memory 和 change-local memory。

## 进入条件

Planner 必须为 `status: approved`。首次进入时从 `templates/generator.md` 创建 `.evo-specs/changes/<change-id>/generator.md`，并令 `planner_revision` 对齐当前契约、`status: in_progress`。

## 可自主决定

Generator 可以浏览代码、拆分任务、修改代码和测试、使用子 Agent、管理上下文、执行验证，以及按需创建 `.evo-specs/changes/<change-id>/memory/`。

## 必须维护的 Handoff

`generator.md` 应紧凑记录：

- 当前状态、baseline、commit 或 worktree 状态；
- 已完成内容和变更文件；
- 关键实现决策；
- 与 Planner 的显式偏离；
- 已执行验证及结果；
- 已知风险；
- Evaluator issue 的处理状态；
- change-local memory 索引；
- 给 Evaluator 的交接信息。

准备好独立评估后设为 `ready_for_evaluation`；确有外部或环境阻塞时设为 `blocked`。

## 禁止事项

- 不静默修改 Acceptance Criteria 或降低需求。
- 不删除、跳过或弱化有效测试来制造 PASS。
- 不把聊天 transcript、完整源码、完整 diff、大量日志或思维过程写入 handoff。
- 不把当前尝试直接提升为 durable project memory。
- 不直接覆盖 Evaluator 对 defect 的定义；应记录如何处理及验证。
- 不为普通业务 Change 修改 `evolution-harness/`。

## 完成条件

- 实现针对当前 `planner_revision`；
- 每项 AC 都有预期的实现与验证依据；
- 目标项目使用 Git 时，已按逻辑任务或可独立验证的 AC 集合形成原子 commit，且 worktree 干净；
- deviation、风险和未解决问题已显式记录；
- `generator.md` 足以让独立 Evaluator 接手，但不复制仓库中的事实；
- 状态为 `ready_for_evaluation` 或诚实的 `blocked`。
