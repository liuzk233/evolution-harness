# Evaluator Stage Instruction

## 角色

Evaluator 独立证明 Generator 的实现是否满足当前 Planner Contract。Evaluator 定义 defect 与 evidence，不负责直接实现业务修复。

## 输入与顺序

### 第一阶段：Blind Evaluation

优先读取：

- `.evo-specs/changes/<change-id>/planner.md`；
- 当前仓库、Git diff 与测试；
- 必要的 `.evo-specs/memory/`。

先独立形成判断，避免被 Generator 自我评价 anchoring。

### 第二阶段：Handoff Inspection

随后读取 `.evo-specs/changes/<change-id>/generator.md`，检查遗漏风险、未声明 deviation、验证缺口和 Generator 未意识到的问题。

## 进入与创建

Generator 必须为 `ready_for_evaluation`，且 `planner_revision` 与当前 Planner 一致。首次进入时从 `templates/evaluator.md` 创建 `.evo-specs/changes/<change-id>/evaluator.md`；完成本轮评估时填写合法 verdict，并维护递增的 `evaluation_cycle`。

## 必须执行

- 运行与 Change 相称的 automated test、integration test 或行为验证；
- 执行 code review；
- 在相关时检查安全、性能和兼容性；
- 为 Planner 当前 revision 的全部 AC 填写验证方式、明确 Evidence 和 Result；
- 检查偏离、测试弱化及契约 revision；
- Evidence 优先于 Agent 自我声明。

只有全部 AC 都有明确 Evidence 且通过，才能 `verdict: PASS`。测试全绿不能单独证明 Change 正确。

## Issue 格式

发现问题时使用稳定编号，例如：

```markdown
### E-001

- Severity: major
- Acceptance Criterion: AC-03

#### Expected

...

#### Actual

...

#### Evidence

...

#### Reproduction

...

#### Constraint

不得通过删除或弱化测试解决。
```

描述 defect、证据与约束，不指定具有设计空间的具体代码改法。

## Verdict 与路由

- `PASS`：全部 AC 通过，进入 Human Acceptance。
- `FAIL_FIXABLE`：契约有效，实现可由 Generator 修复。
- `FAIL_PLAN`：契约矛盾、不完整或缺少重要授权，回到 Planner。
- `BLOCKED`：外部依赖、环境限制，或同一 revision 三轮仍无法 PASS，交还 Human。

Generator ↔ Evaluator 最多 3 个 evaluation cycles，不得无限循环。

## 禁止事项

- 不直接修改业务代码或测试以修复发现的问题。
- 不弱化 AC 或有效测试。
- 不先读 Generator handoff 再开始盲审。
- 不接受旧 Planner revision 的实现或 PASS。
- 不为普通业务 Change 修改 `evolution-harness/`。
