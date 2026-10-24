# evolution-harness 协议

## 1. 目标与边界

本协议用四个稳定责任域约束一次软件 Change：Planner、Generator、Evaluator、Human Acceptance。Harness 约束阶段权限、Artifact、状态、交接和不可违反的规则；代码探索、任务拆分、子 Agent、上下文管理、测试执行与具体实现方式由 Agent 自主决定。

Harness Definition 位于目标项目的 `evolution-harness/`。Project Runtime Data 位于项目根目录 `.evo-specs/`。普通 Change 不得混淆或跨越这两个边界。

进入 Harness 前必须先判断适用性。独立请求若范围明确、低风险、可逆、可立即验证，且不改变产品行为、公共接口、持久化数据语义、架构或依赖、安全边界，则属于轻量操作，直接执行且不得创建或续接 Change Artifact。轻量操作若属于某个活动 Change 的实现内容，仍归入该 Change；Human 明确要求使用 Harness 时从其要求；边界不确定时进入 Planner。

## 2. Canonical Artifact

每个 Change 使用稳定的内部 `change-id`。规则生效后新建的 Change 使用中文目录名，运行数据位于：

```text
.evo-specs/changes/<中文名称>/
├── planner.md
├── generator.md
├── evaluator.md
├── acceptance.md
└── memory/
```

四个 Markdown 文件是唯一 canonical Change Artifact，但必须按阶段懒创建：

1. Planner 首次进入时创建 `planner.md`。
2. Generator 首次进入时创建 `generator.md`。
3. Evaluator 首次进入时创建 `evaluator.md`。
4. Human Acceptance 首次进入时创建 `acceptance.md`。

不得预生成空 Artifact，也不得创建 `STATE.md`、`state.json`、数据库或 workflow state。Artifact 是否存在及其 frontmatter 就是 canonical state。

上述目录命名规则及以下归档命名规则仅适用于本规则生效后新建的 Change；现有活动项及归档项继续沿用原命名规则，不因本规则更名或迁移。

适用新规则的 Change 关闭后，整个 `<中文名称>/` 目录移入 `.evo-specs/changes/archive/YYYY-MM-DD-<中文名称>/`，Artifact 内容保持不变。`YYYY-MM-DD` 取 `acceptance.md` 中最终 `ACCEPTED` 记录的实际验收通过日期，不取 Change 创建日期或执行归档的日期。`archive/` 按需创建，仅作历史参考，不参与状态推导。

目录名称与内部 `change-id` 分离，Artifact 字段与 Git 分支规则保持不变，`temp/<change-id>` 仍使用内部标识。其他文档中的 `<change-id>` 路径示意以本节规则及实际目录名为准；归档路径同样按本节规则解释。

## 3. Frontmatter 契约

Planner：

```yaml
---
change: add-user-login
stage: planner
revision: 1
status: approved
---
```

合法状态：`draft`、`approved`。

Generator：

```yaml
---
change: add-user-login
stage: generator
planner_revision: 1
status: ready_for_evaluation
---
```

合法状态：`in_progress`、`ready_for_evaluation`、`blocked`。

Evaluator：

```yaml
---
change: add-user-login
stage: evaluator
planner_revision: 1
evaluation_cycle: 1
verdict: PASS
---
```

合法 verdict：`PASS`、`FAIL_FIXABLE`、`FAIL_PLAN`、`BLOCKED`。

Acceptance：

```yaml
---
change: add-user-login
stage: acceptance
planner_revision: 1
status: PENDING
---
```

合法状态：`PENDING`、`ACCEPTED`、`REJECTED_DEFECT`、`REJECTED_INTENT`。

同一 Change 的所有 Artifact 的 `change` 必须一致，值为稳定的内部 `change-id`，不要求与目录名一致。Generator、Evaluator、Acceptance 的 `planner_revision` 必须与当前 Planner revision 一致。

## 4. 阶段与路由

### Planner

Planner 探索仓库、澄清人类意图，并将当前行为、目标行为、范围、非目标、约束和可观察 Acceptance Criteria 写入契约。`status` 未达到 `approved` 前不得正式实现。

Planner 当前 revision 中的全部 Acceptance Criteria 都必须满足。建议、偏好或实现方向必须放入 Notes、Preferences、Non-goals 或 Implementation Direction 等非 AC 区域，不建立额外的 AC 类型系统。

### Generator

Generator 只针对已批准的 Planner revision 实现。它不得静默修改 AC、降低要求、弱化测试或把未经验证的结论提升到长期 memory。

`generator.md` 是 compact execution handoff，不是 transcript。它记录 baseline、worktree、完成内容、变更文件、关键决策、偏离、验证、风险、Evaluator issue 状态、change-local memory 索引和交接信息。

### Evaluator

Evaluator 独立证明实现是否满足 Planner Contract，包含自动化测试、集成或行为验证、code review、AC traceability，以及与 Change 相关的安全、性能和兼容性检查。

Evaluator 优先进行 Blind Evaluation：读取 `planner.md`、仓库、Git diff、测试和必要的长期 memory，先形成独立判断；随后进行 Handoff Inspection，读取 `generator.md` 检查遗漏、风险和未声明偏离。

Evaluator 只定义 defect 和 evidence，不直接实现业务修复。Issue 使用 `E-001` 等稳定编号，并描述 Severity、关联 AC、Expected、Actual、Evidence、Reproduction 和 Constraint。

Evaluator 可以使用独立 context；架构允许未来配置不同 model/provider，但 v0.1 不实现或伪造模型调度。

### Human Acceptance

只有 Evaluator `PASS` 后才能进入 Human Acceptance。Human 重点确认产品行为、UX、业务语义、工作流和未能完全形式化的真实意图。

决策路由：

- `ACCEPTED`：Change 关闭并归档，允许考虑 memory consolidation/promotion。
- `REJECTED_DEFECT`：Generator → Evaluator → Human Acceptance。
- `REJECTED_INTENT`：Planner revision 增加 → Generator → Evaluator → Human Acceptance。
- 新需求：接受满足原目标的 Change 后，创建新 Change。

## 5. 状态推导

状态按以下优先规则从当前 revision 的 Artifact 推导：

| 条件 | 下一步 |
|---|---|
| Change 不存在 | Planner 创建目录和 `planner.md` |
| `planner.status = draft` | Planner |
| `planner.status = approved` 且 `generator.md` 不存在 | Generator |
| `generator.status = in_progress` | Generator |
| `generator.status = blocked` | Human |
| `generator.status = ready_for_evaluation` 且有效 `evaluator.md` 不存在 | Evaluator |
| `evaluator.verdict = FAIL_FIXABLE` | Generator |
| `evaluator.verdict = FAIL_PLAN` | Planner，必要时 Human |
| `evaluator.verdict = BLOCKED` | Human |
| `evaluator.verdict = PASS` 且有效 `acceptance.md` 不存在 | Human Acceptance |
| `acceptance.status = PENDING` | Human Acceptance |
| `acceptance.status = REJECTED_DEFECT` | Generator |
| `acceptance.status = REJECTED_INTENT` | Planner revision |
| `acceptance.status = ACCEPTED` | Change CLOSED，按第 2 节目录命名规则归档至 `changes/archive/` |
| Change 位于 `changes/archive/` | 终态；仅历史参考，新需求创建新 Change |

“有效”表示 Artifact 的 `planner_revision` 与当前 Planner revision 一致。旧 revision 的 PASS 或 Acceptance 不得用于当前状态。

## 6. Evaluation Loop

协议字段：

```yaml
max_evaluation_cycles: 3
```

`FAIL_FIXABLE` 路由为 Evaluator → Generator → Evaluator。`evaluation_cycle` 每次重新评估递增；同一 Planner revision 连续三轮仍不能 PASS 时，verdict 必须为 `BLOCKED` 并交还 Human，不得无限自动循环。

## 7. AC Traceability

Evaluator 必须为 Planner 当前 revision 的全部 AC 提供明确 Evidence：

```markdown
## Acceptance Criteria 验证矩阵

| AC | 验证方式 | Evidence | Result |
|---|---|---|---|
| AC-01 | automated test | ... | PASS |
| AC-02 | integration test | ... | PASS |
| AC-03 | code inspection | ... | FAIL |
```

只有全部 AC 都有明确 Evidence 并通过时才能 `verdict: PASS`。测试全绿只是 evidence 的一部分，不等同于 Contract 已满足。

## 8. Memory 生命周期

Change 实际目录下的 `memory/` 是可选的 Change-local working memory；`.evo-specs/memory/` 是 durable project memory。详细质量和 promotion 规则见 `memory.md`。

只有 Human Acceptance `ACCEPTED` 后，Agent 才能考虑 consolidate/promote 当前知识。Promotion 不得机械复制 Change Summary。

## 9. Git 边界

`.evo-specs/changes/` 默认视为项目本地 Change runtime，建议目标项目忽略：

```gitignore
# evolution-harness change runtime
.evo-specs/changes/
```

`.evo-specs/memory/` 是否进入 Git 由项目自行决定。Git implementation history 与 Change 协作状态各有职责，不互相替代。

目标项目使用 Git 时，Generator 应将每个逻辑任务或可独立验证的 AC 集合形成一个原子 commit；每个 commit 只包含同一目的的实现与验证。进入 `ready_for_evaluation` 前，当前 Change 的修改必须全部提交，worktree 必须干净。

## 10. Invariants

- **I-01**：一个 Change 表达一个独立的人类意图。
- **I-02**：Planner 未达到 `approved`，Generator 不得进入正式实现。
- **I-03**：Generator 不得静默修改 Acceptance Criteria。
- **I-04**：Generator 与 Evaluator 是不同责任角色；Evaluator 应尽可能使用独立 context，架构上支持不同模型。
- **I-05**：Evaluator 不负责直接实现业务修复。
- **I-06**：Evaluator PASS 后仍必须经过 Human Acceptance。
- **I-07**：未被 Human Acceptance 接受的 Change，其知识不得自动 promotion 为长期 memory。
- **I-08**：Evaluator 与 Generator 自动修复循环默认最多 3 次。
- **I-09**：任何偏离 Planner 的实现必须显式记录。
- **I-10**：不得通过删除、跳过或弱化有效测试来制造 PASS。
- **I-11**：Evidence 优先于 Agent 自我声明。
- **I-12**：如果当前问题属于新需求而不是当前 Change defect，创建新 Change，不扩大原 Change。
- **I-13**：普通项目 Change 可以读取 `evolution-harness/`，但不得为了当前业务 Change 修改 Harness 本体；协议变更必须作为显式 Harness maintenance。
- **I-14**：归档是终态。不得恢复或进入已归档 Change 的流程，不得复用归档目录中已占用的 `change-id`。
