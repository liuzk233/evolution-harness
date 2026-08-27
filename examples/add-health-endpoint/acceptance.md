---
change: add-health-endpoint
stage: acceptance
planner_revision: 1
status: ACCEPTED
---

# Human Acceptance

## Change Summary

服务现在提供无需登录的轻量健康检查端点，供部署平台判断进程是否存活。

## 请人工重点验证

1. 部署平台能够将 `GET /health` 配置为存活探针。
2. 返回语义符合“仅报告进程存活”，不会让使用者误认为外部依赖也已检查。

## Evaluator 结果

PASS

## Known Deviations

无

## Human Feedback

行为和范围符合预期，不需要深度依赖检查。

## Decision

ACCEPTED

此处是 Harness 自带的静态示例。真实运行时文件位于 `.evo-specs/changes/add-health-endpoint/acceptance.md`。
