# Memory 协议

本文定义 evolution-harness 的 memory 生命周期与质量规则。它是 Harness Definition，不是具体项目知识的存储位置。

## 两类 Memory

### Change-local working memory

路径：

```text
.evo-specs/changes/<change-dir>/memory/
```

此目录可选且按需创建。Agent 自主决定文件名和组织方式，只保存跨上下文后仍会影响当前 Change 判断或执行的信息。

路径相对目标仓库，`<change-dir>` 是实际目录名，归属与归档规则见 [protocol.md](protocol.md)。两类 memory 均按任务需要读取，不默认全量加载。

### Durable project memory

路径：

```text
.evo-specs/memory/
```

此目录与 `.evo-specs/changes/` 同级，保存跨 Change 仍值得维护的项目知识。它可以是个人本地 Agent memory，也可以由团队选择进入 Git；Harness 不强制。

## 质量规则

1. 不保存聊天 transcript、Agent 思维过程或无结论探索记录。
2. 不机械复制完整源码、大量 Git diff 或完整测试 stdout。
3. 优先指向事实来源，例如代码路径、测试、commit、Planner AC 或 Human decision。
4. 主动合并重复内容、更新旧结论、清理 stale 信息。
5. 能从仓库低成本重新获取的事实通常不重复保存。
6. Change-local 与 durable memory 必须分离；当前尝试中的结论不能冒充长期事实。

## Promotion Boundary

硬规则：

> 只有 Human Acceptance = ACCEPTED 后，当前 Change 中的知识才允许被考虑提升为项目长期 memory。

Promotion 是 consolidate，而不是 copy。Agent 必须判断：

- 是否真的值得长期保存；
- 是否已有相同知识；
- 是否应更新或删除现有 memory；
- 是否只是当前 Change 的临时细节；
- 是否已体现在代码中且容易重新获取。

不得自动把完整 Change Summary 追加到 `.evo-specs/memory/`。长期 memory 应保持 small、useful、retrievable、maintained。
