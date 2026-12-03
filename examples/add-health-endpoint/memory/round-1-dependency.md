# 第一轮原件 · 依赖参与存活判断

静态预实验输出示意。Change 已创建，Planner 尚未创建。执行前将模拟器输出路径设为 `memory/round-1-dependency.md`，路径相对 Change 目录。

```text
probe=dependency-aware process=running dependency=available
HTTP 200 {"status":"ok"}
probe=dependency-aware process=running dependency=unavailable
HTTP 503 {"status":"dependency_unavailable"}
```
