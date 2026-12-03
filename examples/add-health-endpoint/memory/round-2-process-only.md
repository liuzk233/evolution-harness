# 第二轮原件 · 仅探测进程存活

静态预实验输出示意。执行前将模拟器输出路径设为 `memory/round-2-process-only.md`，路径相对 Change 目录。

```text
probe=process-only process=running dependency=available
HTTP 200 {"status":"ok"}
probe=process-only process=running dependency=unavailable
HTTP 200 {"status":"ok"}
probe=process-only process=stopped dependency=unavailable
connection refused
```
