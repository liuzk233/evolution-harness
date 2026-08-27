---
change: <change-id>
stage: evaluator
planner_revision: <revision>
evaluation_cycle: 1
verdict: <PASS|FAIL_FIXABLE|FAIL_PLAN|BLOCKED>
---

# Evaluator Report

## Blind Evaluation

记录在读取 Generator handoff 前，通过 Planner、仓库、diff、测试与必要 memory 得出的独立结论。

## Handoff Inspection

记录读取 `generator.md` 后发现的遗漏、偏离、风险或补充证据。

## Automated / Integration Verification

| 检查 | 结果 | Evidence |
|---|---|---|
| 待填写 | 待填写 | 待填写 |

## Code Review

记录与当前 Change 相关的正确性、可维护性、安全、性能或兼容性结论。

## Acceptance Criteria 验证矩阵

Planner 当前 revision 的全部 AC 必须有明确 Evidence 并通过，才能给出 PASS。

| AC | 验证方式 | Evidence | Result |
|---|---|---|---|
| AC-01 | 待填写 | 待填写 | PASS / FAIL |

## Issues

无；如有，按以下结构填写。

### E-001

- Severity: major
- Acceptance Criterion: AC-01

#### Expected

待填写。

#### Actual

待填写。

#### Evidence

待填写。

#### Reproduction

待填写。

#### Constraint

不得通过删除、跳过或弱化有效测试解决。

## Verdict Rationale

说明 verdict 如何由 Evidence 与全部 AC 的结果得出。

## Route

填写 Human Acceptance、Generator、Planner 或 Human。
