# evolution-harness 协议

## 1. 适用性、归属与权限

本协议维护状态、权限、路由、有效性和归档规则；[memory.md](memory.md) 维护记忆规则。阶段文件提供工作方法，模板提供填写结构，GO 与 README 仅作导航。

先确认目标仓库根目录。Harness Definition 位于其 `evolution-harness/`，运行数据位于该目标仓库的 `.evo-specs/`；共享 Definition 的不同目标仓库也各自保存运行数据，不在 Definition 内创建运行态 Artifact。普通业务 Change 只读 Definition；协议变更须明确作为 Harness maintenance。

独立请求若范围明确、低风险、可逆、可立即验证，且不改变产品行为、公共接口、持久化语义、架构／依赖或安全边界，直接执行，不创建或续接 Change。属于活动 Change 的实现仍归该 Change；Human 指定使用 Harness 时遵从其要求，边界不确定时进入 Planner。

一个 Change 表达一个独立人类意图。Planner 形成契约并原样保存当前完整计划；当前 revision 获 Human 明确批准后 Generator 才能正式实现。批准及最终验收决定须来自 Human 或其明确委托，Agent 可代记来源，不得自行批准。Generator 不得静默修改 AC，偏离须显式记录；目标、范围、约束或验收口径变化时回 Planner、递增 revision 并重新批准。建议、偏好与实现方向放在非 AC 区域。新增需求另建 Change，不扩大已批准范围。

Evaluator 独立检查仓库与原始证据，不以实现自述代替判断，不直接修业务代码；可由同一 Agent 切换责任承担，尽可能使用独立上下文，无特定 Agent、模型或 Skill 依赖。自动化执行不代替人工最终决定。

保留既有提交、人工修改、数据、资产和历史证据；不得删除、跳过或弱化有效测试制造通过。凭据不得明文写入 Artifact、日志或提交。删除数据、迁移、生产写入和外部不可逆操作须有明确授权及相应验证。

## 2. Artifact 与归档

每个 Change 使用不复用的稳定内部 `change-id`。实际目录名由目标项目决定，可与内部标识不同。路径占位符 `<change-dir>` 始终指实际目录：

```text
<目标仓库>/.evo-specs/changes/<change-dir>/
  planner.md
  generator.md
  evaluator.md
  acceptance.md
  memory/         # 按需创建，包含 index.md 与留存原件
```

四份 Markdown 是唯一 canonical Change 状态，各阶段首次进入才从对应模板创建；不预建空 Artifact、目录或 `.gitkeep`，不增加 STATE.md、state.json、数据库或第二套队列。frontmatter 表示当前对象，正文保留必要的历史轮次、缺陷和决定依据，不让历史记录参与当前路由。

可以先建实际 Change 目录，按 [memory.md](memory.md) 留存预实验、比较、人工选稿或缺陷复现。创建 `planner.md` 才进入正式规划；预实验结论可用于决定是否立项，正式实施仍需当前 Planner revision 获批。跨 CLI 交接只需传递目标仓库中该 Change 的实际路径。

有效 `ACCEPTED` 后 Change CLOSED，整个目录移入 `.evo-specs/changes/archive/YYYY-MM-DD-<change-dir>/`，内容保持不变；日期取最终人工验收通过的实际日期，非创建或归档执行日期。旧活动项沿用实际目录，旧归档保留原路径，不批量迁移。归档是终态，仅历史参考，不恢复、不续跑、不复用其标识。Git 合并如由目标项目要求，须在有效验收后、历史保留且无冲突地完成；关闭前出现实现变化或证据失效，先按下述规则重验。

## 3. Frontmatter 与评估对象

字段结构见四份模板，约束集中如下：

| Artifact | 必需字段与合法值 |
|---|---|
| 全部 | `change` 为同一内部标识；`stage` 为文件对应的 planner / generator / evaluator / acceptance |
| Planner | `revision` 为正整数；`status`: draft / approved |
| Generator | `planner_revision`、`evaluation_cycle` 为正整数；`implementation_commit`；`status`: in_progress / ready_for_evaluation / blocked |
| Evaluator | 同 Generator 的三个对象字段；`verdict`: PASS / FAIL_FIXABLE / FAIL_PLAN / BLOCKED |
| Acceptance | 同 Generator 的三个对象字段；`status`: PENDING / ACCEPTED / REJECTED_DEFECT / REJECTED_INTENT |

Git 项目的 `implementation_commit` 是**目标仓库**中完成实现与自测的完整提交 SHA（由 `git rev-parse HEAD` 取得，不使用短 SHA 或 Harness 仓库 SHA，不设计多仓库映射）。Generator 实现中可为 `null`，交评估前必须补齐；Evaluator 与 Acceptance 必须复制被评估对象的 SHA。非 Git 项目用 `null`，在正文提供可核验的实现快照标识，变化与轮次规则相同。

评估对象为 `(planner_revision, implementation_commit, evaluation_cycle)`，非 Git 时还须核对快照。Generator 提供待评轮次，Evaluator 完成本轮才发布 verdict，Acceptance 绑定该轮 PASS。更新对象前，须在原 canonical Artifact 正文保留已交评对象、结论及人工反馈依据，以核对已用轮次，不另建状态系统。修改报告期间不得留下冒充本轮完成结论的 frontmatter；旧报告可留存，但只有对象完整匹配才有效。无有效报告不等于 PASS。

### 轮次与失效

- 首次交付为 cycle 1。失败修复、人工 `REJECTED_DEFECT` 后修复，以及评估完成后任何实现变化或必要重评，先将 Generator 设为 `in_progress`，在同一 revision 下取已交评最高轮次 + 1；就绪时更新 SHA 并交评。无实现变化的重新评估也递增轮次，不能覆盖旧轮伪装首次评估。评估尚未完成时的补充检查仍属该轮。
- revision 更新后 Generator 必须重新对齐、从 cycle 1 开始；旧 revision 的实现交付、PASS、失败和人工决定全部不参与当前路由。原始证据能否复用另按第 5 节判断，不能直接沿用旧报告结论。
- 同一 revision 新轮次使旧失败、旧 PASS、旧人工拒绝及旧 ACCEPTED 均不再控制路由，即使 SHA 未变。保留缺陷编号与旧决定依据；新轮 PASS 后重新记录本轮人工决定，不把旧拒绝改写成接受。
- `max_evaluation_cycles: 3`：同一 revision 最多自动交评三轮，PASS 不重置计数。第三轮仍不能 PASS 时 Evaluator 必须给出 `BLOCKED`；第三轮 PASS 后若人工拒绝或发生实现变化，需要第四轮时先由 Generator `blocked` 交 Human，不自动开始第四轮。Human 须明确处理阻塞，不得通过删报告、改编号或无实质契约变化的 revision 绕过上限。

### Git 差异与仅记录提交

Generator 按逻辑任务或可独立验证的 AC 集合原子提交。交评前 Change 修改全部提交且工作树干净；不得覆盖原有人工作业来凑干净，应先隔离或交还。基线可在正文记录一个完整 SHA，文件清单、diff、分支及提交历史由 Git 查询，不要求手抄。

评估和验收时核对 `implementation_commit` 在目标仓库可解析，并检查它到当前 HEAD 的完整差异及工作树（含未跟踪文件）。HEAD 相同且干净可直接核对；HEAD 不同时，须先证明该 SHA 是 HEAD 的祖先，再逐项证明**所有中间提交及最终差异都只追加交接／证据索引记录**、原记录未改写、无实现／测试／配置／依赖／环境及原始证据变化，才允许保留原 SHA、轮次和结论。记录核查范围、命令与结论，不能只按文件名、提交说明或最终树相同放行。未提交的仅记录追加也须先提交再核查。

任何实现变化、证据改写或无法证明仅记录追加的差异均使旧结论失效，回 Generator 更新对象并重评；不得仅把旧报告 SHA 改成 HEAD。只有追加记录不增加 cycle，避免将交接提交误算为实现变化。环境变化虽可能不产生 Git diff，也须按第 5 节处理。

### 旧活动项恢复

恢复时先核对目标仓库、当前 revision、实际实现、历史轮次及人工决定，补齐 Generator／Evaluator／Acceptance 缺失的对象字段。只有原始证据能够证明绑定关系时才补齐并保留结论，不按当前 HEAD 猜填；无法证明则视为无有效交付，由 Generator 重新交评，保守保留已用轮次，次数不明交 Human。归档不批量补字段。

## 4. 路由（从上到下，首个命中）

先按第 3 节核对有效性，旧对象报告不参与下表；同名文件存在不代表有效。旧活动项缺字段先按恢复条款处理；其余格式损坏、标识冲突、轮次倒退或绑定无法判定时停止自动路由并交 Human 核对。

| 条件 | 下一步 |
|---|---|
| 已在 archive/ | 终态，仅历史参考 |
| 无 Planner | 可继续预实验；决定正式规划时进入 Planner |
| Planner draft | Planner |
| 无 Generator 或其 planner_revision 不是当前 revision | Generator；旧活动项先核对补齐 |
| Generator blocked | Human |
| Generator in_progress | Generator |
| 当前实现／环境已变化且不满足复用条件 | Generator 更新交付对象；超轮次则 blocked → Human |
| Generator ready_for_evaluation，无匹配 Evaluator | Evaluator |
| 匹配 Evaluator BLOCKED | Human |
| 匹配 Evaluator FAIL_PLAN | Planner 修订并重新批准 |
| 匹配 Evaluator FAIL_FIXABLE | Generator 开始下一轮；超轮次则 blocked → Human |
| 匹配 Evaluator PASS，无匹配 Acceptance 或其为 PENDING | Human Acceptance |
| 匹配 Acceptance REJECTED_DEFECT | Generator 开始下一轮；超轮次则 blocked → Human |
| 匹配 Acceptance REJECTED_INTENT | Planner 修订、递增 revision 并重新批准 |
| 匹配 Acceptance ACCEPTED | CLOSED，按第 2 节归档 |

Acceptance 只有绑定有效 PASS 才参与路由，不能抢在新轮评估之前；Generator 新轮已就绪时，即便旧 FAIL 或拒绝文件仍在，也先走新轮 Evaluator。

## 5. 跨阶段证据

各阶段按 [memory.md](memory.md) 将留存原件直接产出到当前 Change 的 `memory/`，阶段文件以 Change 内相对链接引用同一份原件。Generator 自测；Evaluator 先从契约、仓库和 diff 独立判断，再审查 Generator 的证据、缺口与偏离，独立复现关键风险（受影响行为、失败路径、数据保护等）。Acceptance 复用有效证据，补充真实入口与工作流、UX 和业务语义的观察。具备合适工具时 Agent 主动代跑，Human 指定亲自操作时尊重安排；无可用能力则明确缺口并安排人工验证。

证据可复用须同时满足：可访问且可追溯到原始输出／观察、执行方式、结果、实现对象及相关环境／输入；覆盖的 AC 语义未变；差异核查证明相关实现、测试、依赖、配置、环境与数据条件未改变；没有相反的新发现。复用时引用原件、适用 AC、差异核查及局限。

实现或测试变化影响覆盖范围、契约语义变化、关键依赖／环境／输入改变、证据缺失或不可信、出现新缺陷或相反观察时，必须重验受影响项及相关回归；无法界定影响范围时扩大至能重新建立信任的检查集合。阶段切换不自动触发全量重跑。新 revision／轮次须重新形成全部 AC 的有效证据矩阵，注明复用和新执行项。

Evaluator 只有当前 revision **全部 AC** 均有有效证据并通过、且无阻断缺陷时才能 PASS。缺陷用稳定 `E-001` 等编号，记录严重度、关联 AC、预期／实际、复现步骤、原始证据和修复约束；结论以证据为准。Acceptance 保存交付证据引用、人工确认事项及 Human 反馈原文或可追溯来源、日期与最终决定。自动证据覆盖全部 AC 也不能替代人工最终决定。

## 6. Git 与记忆导航

Git 项目应跟踪 `planner.md`，提交每一获批版本以便从 Git 查询旧版全文。其余运行态材料是否纳入 Git 由目标项目决定；使用忽略规则时须保留 Planner 的版本历史。Definition 是否纳入目标仓库 Git 由项目决定。记忆的存储、按需读取与验收后的 promotion 见 [memory.md](memory.md)。
