# 协议维护验证记录

本次为直接授权的 Harness maintenance，未建立 Change、运行态 Artifact 或正式阶段流程。以下是规则走查与离线检查结果，不是对示例服务的实际验收。规则来源始终是 [protocol.md](../protocol.md)。

## 一致性检查

2026-10-27 完成一次性离线验证：10 组检查通过，覆盖本仓库全部 Markdown 的本地链接及锚点、UTF-8、模板／示例 frontmatter 字段、交付对象一致性、全部 AC 矩阵、栏目结构及规则归属；`git diff --check` 通过。验证脚本为临时工具，不作为新的协议执行器纳入仓库。

静态示例的 SHA、日志与人工反馈均明确为虚构；示例原始证据单独保存并交叉引用。Generator 最多四个主栏目，Evaluator 和 Acceptance 各三个，示例省略空可选栏目。

## 场景走查

路由使用内存对象进行表驱动核对，未写运行态 Artifact。表中 r 为 revision，c 为 cycle，S 为实现 SHA。

| 场景 | 输入与预期结果 |
|---|---|
| 首次交付 | 无契约／draft → Planner；批准后无 Generator → Generator；就绪 r1/S1/c1 无评估 → Evaluator；PASS → 人工验收；有效 ACCEPTED → 关闭 |
| 失败修复 | r1/S1/c1 失败 → Generator；修复交付 r1/S2/c2 后，旧失败留存仍 → Evaluator |
| 人工拒绝后修复 | 本轮 PASS 加 REJECTED_DEFECT → Generator；新轮交付后旧拒绝不参与路由；新轮 PASS 后重新等待 Human |
| revision 更新 | r2 draft → Planner；批准后旧 r1 交付 → Generator；r2/c1 就绪时旧报告全部无效 |
| 旧报告残留 | 组合旧失败／PASS／BLOCKED 与旧拒绝／接受；新轮先评估，再等待本轮人工决定；SHA 未变但 cycle 改变也一样 |
| 仅记录提交 | 逐提交核查只追加交接记录且工作树干净 → 原对象和证据可继续使用；未提交记录须先提交 |
| 实现变化 | 代码变化 → 原结论失效并交回 Generator；即使后续撤销代码、最终 diff 只剩记录，仍不能按仅记录提交放行 |
| 旧活动项恢复 | 证据可证明绑定关系 → 核对补齐；不可证明 → 重新交付；历史轮次不明 → Human；归档保持原样 |
| 三轮阻塞 | 第三轮未过 → BLOCKED；第三轮 PASS 可验收，但拒绝修复／实现变化需要第四轮时阻塞，PASS 不清零 |

同时核对 FAIL_PLAN、REJECTED_INTENT 回 Planner，in_progress 留 Generator、blocked 交 Human，归档始终仅供历史参考。

## 两个目标仓库

在系统临时目录创建独立 Git fixture：`service-alpha` 与 `library-beta`。它们使用同一协议和相同 Change 标识，但各自运行路径分别解析到自身根目录的 `.evo-specs/changes/shared-id/`，均不落入 Harness Definition；这些路径只计算、不创建。

两个仓库各有实际、不同的完整 SHA；在另一仓库解析该 SHA 失败，确认不能互用。两边均实际提交了交接记录追加、实现变化及撤销实现变化，逐提交核查结果符合上表。fixture 仅含普通源文件与交接日志，不含 canonical Artifact；临时目录执行后清理。

证据复用另按协议逐项核对：AC、覆盖实现及环境不变才复用；实现／测试／契约语义／依赖／环境／数据变化、原始证据缺失及相反观察均补验受影响范围。阶段切换本身不要求全量重跑。全部 AC 有效证据和 Human 最终决定均保留。

## 篇幅口径

以维护前 `353fd271752ef2a9b3dfdd4bed4f7523853baa87` 的同一组 16 份 Markdown（GO、README、protocol、memory、四份阶段、四份模板、四份示例）比较，统一 UTF-8 无 BOM、LF：

| 指标 | 修改前 | 修改后 | 减少 |
|---|---:|---:|---:|
| 字符 | 23,219 | 13,781 | 40.6% |
| UTF-8 字节 | 36,221 | 25,939 | 28.4% |
| 行数 | 1,064 | 442 | 58.5% |

新增静态证据与本记录另计；计入后二者的总篇幅仍低于维护前的文档总篇幅。验证脚本不随协议分发，不增加日常加载量。

未调用模型 API，未运行外层项目业务测试，未修改目标协议之外的项目配置或业务文件。
