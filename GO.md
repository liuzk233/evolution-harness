# GO

先读 [RULES.md](RULES.md)（4 条人类判断红线）；所有状态机、指纹与门禁由 `eh.py` 校验。

1. 先运行 `eh status [id]` 体检并获取唯一路由，勿凭记忆猜状态。
2. 契约在 `.evo-specs/changes/<id>/spec.md`（Git 跟踪，获批只读）；状态与便签在主仓 `.evo-specs/.local/<id>/`（非 Git）。

```bash
# Agent 命令
eh init <id> --title "..."
eh status [id] [--json]
eh handoff <id> --stage generator [--status ready|blocked]
eh handoff <id> --stage evaluator --verdict <PASS|FAIL_FIXABLE|FAIL_PLAN|BLOCKED>
eh show <id>
eh adopt <id>

# 人类门禁与关闭（严禁伪造授权）
eh approve <id> --human-quote "..." --date YYYY-MM-DD
eh accept <id> --decision <ACCEPTED|REJECTED_FIX|REJECTED_PLAN> --human-quote "..." --date YYYY-MM-DD
eh close <id> [--delete-branch] [--keep-local]
```
