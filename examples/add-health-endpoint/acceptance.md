---
change: add-health-endpoint
stage: acceptance
planner_revision: 1
implementation_commit: 111111111111111111111111111111111111111a
evaluation_cycle: 1
status: ACCEPTED
---

# Human Acceptance

## 交付概括

静态演示。服务新增匿名存活端点，部署平台可用它判断进程是否运行。响应与认证覆盖见 [本轮评估](evaluator.md#ac-验证矩阵)。

## 人工确认事项

部署平台遇到外部依赖短暂中断时，进程仍返回存活。这符合部署所需的重启语义吗？见 [两轮方案对照](memory/index.md#预实验与取舍)、[第二轮样稿](memory/round-2-process-only.md) 及本轮 [探针观察](memory/acceptance-probe.md)。

## 反馈依据

虚构 Human 反馈（2026-08-28）：“接受。依赖短暂不可用时重启进程没有帮助，进程退出才应触发重启。”据此将示例 Change 整体移至 `.evo-specs/changes/archive/2026-08-28-add-health-endpoint/`，保留目录内相对链接。
