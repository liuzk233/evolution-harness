# Memory 协议

本文定义 evolution-harness 的 memory 生命周期与质量规则。它是 Harness Definition，不是具体项目知识的存储位置。

## 两类 Memory

### Change-local working memory

路径：

```text
.evo-specs/changes/<change-dir>/memory/
```

先建实际 Change 目录，有材料需要留存时再建 `memory/`。预实验、多轮比较、人工选稿和缺陷复现都可先在这里积累材料；`planner.md` 可在决定正式规划后创建。

所有使用 Harness 的项目都将留存的样稿、重要失败样本、对照材料、测试输出、截图和验收附件直接产出到该目录。开始试验、生成、测试或截图前，先设置工具的输出路径或将输出重定向到这里；工具不支持指定位置时，先调整产出方式。目录较小时直接放原件，材料较多时按主题或轮次整理。

`memory/index.md` 是阅读入口。索引只记影响下一步的转折，每条写明为什么做、看到了什么、因此决定怎么走，并相对链接对应原件。四份阶段文件也用 Change 内相对链接指向原件，整个 Change 移入归档后链接仍能打开。

路径相对目标仓库，`<change-dir>` 是实际目录名。读取时从索引定位所需材料。归属与归档见 [protocol.md](protocol.md)。

### Durable project memory

路径：

```text
.evo-specs/memory/
```

此目录与 `.evo-specs/changes/` 同级，保存跨 Change 仍值得维护的项目知识。它可以是个人本地 Agent memory，也可以由团队选择进入 Git；Harness 不强制。

## 索引与长期记忆的质量规则

1. 不保存聊天 transcript、Agent 思维过程或无结论探索记录。
2. 索引和阶段文件链接留存的实际原件；命令、环境、执行结果与实现对象应能从原件或对应阶段记录查到。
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
