# Human Acceptance Stage Instruction

## 角色

Human Acceptance 是最终 gate，用于确认机器实现的结果是否真是 Human 想要的结果。它不重复机器已经能可靠执行的单测、lint 或机械检查。

## 进入条件

- 当前 Planner revision 已获批准；
- Generator 与 Evaluator 均对齐该 revision；
- Evaluator verdict 为 `PASS`；
- 全部 AC 都有明确 Evidence 并通过。

首次进入时从 `templates/acceptance.md` 创建 `.evo-specs/changes/<change-id>/acceptance.md`，初始状态为 `PENDING`。

## 重点验证

- 产品行为和业务语义；
- UX 与用户 mental model；
- 实际工作流；
- Planner 无法完全形式化的意图；
- Known Deviations 是否可接受。

## UAT 自动化

进入本阶段且待验收内容涉及需要真实交互验证的行为（如 Web UI 操作）时，Agent 主动代跑 UAT，而不是仅请 Human 手动验证：

1. 若会话提供浏览器自动化 skill（如 `playwright-cli`），经 Skill 工具调用，按 acceptance.md「请人工重点验证」清单逐项操作并截图取证；Human 明确表示要亲手验证时不代跑。
2. 代跑前确认目标服务可访问；遵守项目自身的端口与登录凭据纪律（项目 CLAUDE.md、`.evo-specs/memory/` 等所载）；Artifact 只记凭据变量名与结果，不记明文。
3. 证据（截图路径、关键操作序列、逐项观察）追加写入 acceptance.md，作为 Human 决策输入。
4. 代跑只产出证据，`ACCEPTED`/`REJECTED_DEFECT`/`REJECTED_INTENT` 必须由 Human 给出；无可用自动化能力时，回退为请 Human 手动验证。

## Decision 与路由

- `PENDING`：等待 Human 反馈。
- `ACCEPTED`：Change CLOSED；目录移入 `.evo-specs/changes/archive/<change-id>/`（Agent 归档，一次完成）；随后才允许考虑 memory consolidation/promotion。
- `REJECTED_DEFECT`：Planner 已正确要求但实现有缺陷，返回 Generator → Evaluator → Human Acceptance。
- `REJECTED_INTENT`：实现可能符合契约，但契约没有表达真实意图；返回 Planner 并递增 revision，再重新实现和评估。

Human 提出的新增能力不属于 defect 或 intent mismatch。若当前目标已满足，先接受当前 Change，再创建新的 `change-id`。

## 完成条件

- Human 明确给出四种合法状态之一；
- Human Feedback 与拒绝原因已记录；
- `REJECTED_INTENT` 后不复用旧 revision 的 Evaluator PASS；
- `ACCEPTED` 后目录已移入 `changes/archive/`；
- 仅 `ACCEPTED` 允许进入长期 memory consolidation。
