# evolution-harness

`evolution-harness` 是面向 Codex 与其他 Coding Agent 的极简四阶段协议。它不替代 Agent 的探索、实现和测试能力，只约束一次软件变更的责任边界、交接 Artifact、状态和硬规则。

核心原则：

> Artifacts over orchestration.

## 三类数据

```text
evolution-harness/
        │
        │ defines
        ▼
.evo-specs/
        ├── changes/   Change runtime
        └── memory/    Durable project knowledge
```

### Harness Definition

复制或 vendored 到目标项目的 `evolution-harness/` 定义 Agent 应该如何工作。它包含协议、阶段说明和 Artifact 模板；普通业务 Change 只能读取，不能修改它。

### Change Runtime

`.evo-specs/changes/` 保存当前项目每个 Change 的协作状态。每个 Change 由稳定的 `change-id` 标识，例如 `add-user-login`，且只表达一个独立的人类意图。

### Durable Project Memory

`.evo-specs/memory/` 保存跨 Change 仍值得维护的项目知识。它不同于 `.evo-specs/changes/<change-id>/memory/` 中只服务当前 Change 的工作记忆。

## 为什么只有四个阶段

```text
Planner
   ↓
Generator
   ↓
Evaluator ←──────┐
   │ FAIL_FIXABLE│
   └─────────────┘
   │ PASS
   ↓
Human Acceptance
```

- **Planner** 把人类意图编译为可验证契约，重点是 Acceptance Criteria，而不是机械任务清单。
- **Generator** 根据已批准契约实现变更，并维护紧凑的执行交接。
- **Evaluator** 独立验证测试、行为、代码质量和每项 AC，不直接修业务代码。
- **Human Acceptance** 最终确认机器实现是否真是人想要的结果。

测试和 code review 是 Evaluator 的内部能力，不构成新的一级阶段。

## 目录结构

安装后的目标项目大致如下：

```text
project/
├── src/
├── evolution-harness/
│   ├── README.md
│   ├── protocol.md
│   ├── memory.md
│   ├── GO.md
│   ├── stages/
│   ├── templates/
│   └── examples/
└── .evo-specs/
    ├── changes/
    │   ├── <change-id>/
    │   │   ├── planner.md
    │   │   ├── generator.md
    │   │   ├── evaluator.md
    │   │   ├── acceptance.md
    │   │   └── memory/
    │   └── archive/         CLOSED Change 的最终存放处
    └── memory/
```

`.evo-specs/` 不在安装时创建。目录、Artifact 和 memory 都只在真正需要时创建，不使用 `.gitkeep` 或空 Artifact 表示状态。

## 开始或继续一个 Change

让 Agent 读取 `evolution-harness/GO.md`，并说明需求或现有 `change-id`。

新 Change 的最小起点只有：

```text
.evo-specs/changes/add-user-login/
└── planner.md
```

Planner 批准后，首次进入 Generator 才创建 `generator.md`；Evaluator 和 Human Acceptance 的 Artifact 同样按需创建。下一阶段由 Artifact 是否存在及其 YAML frontmatter 共同推导，不维护 `STATE.md`。

## Generator 与 Evaluator 循环

Evaluator 只能给出 `PASS`、`FAIL_FIXABLE`、`FAIL_PLAN` 或 `BLOCKED`：

- `FAIL_FIXABLE`：回到 Generator 修复，再由 Evaluator 复验。
- `FAIL_PLAN`：回到 Planner 修订契约，必要时请 Human 决策。
- `BLOCKED`：交还 Human。
- `PASS`：进入 Human Acceptance，不能直接关闭 Change。

Generator 与 Evaluator 的自动修复循环默认最多 3 轮，之后必须 `BLOCKED`。

## Human Acceptance 路由

- `ACCEPTED`：Change 关闭并归档到 `changes/archive/`，之后才允许考虑长期 memory consolidation/promotion。
- `REJECTED_DEFECT`：回到 Generator，再经 Evaluator 和 Human Acceptance。
- `REJECTED_INTENT`：Planner revision 增加，随后重新实现、评估和验收。
- 新需求：原目标满足后先接受当前 Change，再创建新的 Change，禁止 scope creep。

Human Acceptance 聚焦产品行为、UX、业务语义、工作流和用户 mental model，不重复机器能可靠完成的 lint 或单元测试。

## Memory 原则

- Change-local memory 只保存跨上下文仍会影响当前判断的信息。
- Durable project memory 应保持 small、useful、retrievable、maintained。
- 未 `ACCEPTED` 的 Change 不得自动提升知识到项目长期 memory。
- Promotion 是合并、更新、删除和去重，不是复制整个 Change Summary。
- 能从代码低成本重新获取的事实通常无需重复保存。

详细规则见 [memory.md](memory.md)。

## Git 边界

Harness 本体是否由目标项目 Git 跟踪，由项目决定。Change runtime 默认建议忽略：

```gitignore
# evolution-harness change runtime
.evo-specs/changes/
```

`.evo-specs/memory/` 是否进入 Git 不做强制规定：它可以是个人 Agent memory，也可以由团队共享。Git 保存 implementation history；Change Artifact 保存 AI 与 Human 的当前协作状态，两者不是同一个事实来源。

## 最小示例

1. Human 提出“新增健康检查端点”，Agent 确认 `change-id: add-health-endpoint`。
2. Planner 探索仓库并创建 `planner.md`，将可观察结果写为 `AC-01`、`AC-02`，Human 批准 revision 1。
3. Generator 创建 `generator.md`，实现并记录验证与偏离。
4. Evaluator 先盲审契约、代码和测试，再查看 Generator handoff；逐项填写 AC Evidence。
5. Evaluator `PASS` 后创建 `acceptance.md`，Human 将 Decision 更新为 `ACCEPTED`。
6. Agent 仅在此时判断是否值得更新 `.evo-specs/memory/`。

完整静态示例见 `examples/add-health-endpoint/`。真实运行时这些 Artifact 位于 `.evo-specs/changes/add-health-endpoint/`。

## v0.1 不解决什么

v0.1 不提供 CLI、安装器、Web UI、数据库、workflow engine、MCP、RAG、自定义 Agent runtime、多模型自动调度、PR 自动化或 Dashboard。Evaluator 独立 context 和不同 model/provider 是协议允许的未来接口，不伪造当前环境不存在的能力。
