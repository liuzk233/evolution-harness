# evolution-harness (v2)

面向 Coding Agent 的轻量协作契约与状态机门禁：以单一 Python 标准库 CLI (`eh.py`) 强制执行四阶段流转与 Git/AC 完整性，用极薄文档 (`GO.md` + `RULES.md`) 聚焦机器无法判定的 4 条人类判断红线。

## 仓库结构

| 文件 | 用途 |
|---|---|
| [eh.py](eh.py) | 纯 Python 3.10+ 标准库、零第三方依赖单文件 CLI（8 个子命令） |
| [GO.md](GO.md) | Agent 极简入口与 `eh` 命令速查 |
| [RULES.md](RULES.md) | 4 条人类判断红线与本地便签写作纪律 |
| [tests/test_eh.py](tests/test_eh.py) | 基于真实临时 Git 仓库与 `git worktree` 的全场景测试 |

## 状态分轨设计

- **Git 跟踪层**（位于当前工作树 `.evo-specs/`）：
  - `.evo-specs/changes/<change-id>/spec.md`：唯一契约真源（获批后只读，计算 SHA-256 前统一归一化 `\n`）。
  - `.evo-specs/closed.tsv`：不可变关闭账本（`change_id\taccepted_date\tmerge_sha\tsummary`），防 ID 复用并支持 `eh show <id>` 历史还原。
  - `.evo-specs/config.json`：可选配置（零配置提供默认值）。
- **非 Git 本机层**（位于主仓根 `.evo-specs/.local/<change-id>/`，通过 `git worktree list --porcelain` 定位，标准仓 / linked worktree / `--separate-git-dir` 全部共享不脑裂）：
  - `state.json`（`schema_version: 2`）、按需创建的极薄便签 `generator.md` / `evaluator.md` / `acceptance.md` 与 `evidence/`。

## 目标项目接入清单

将本仓库（或 `eh.py` / `GO.md` / `RULES.md`）置于目标项目约定路径（如 `evolution-harness/`），并在目标项目完成以下 3 项接入：

### 1. `.gitignore`

```gitignore
# evolution-harness 本机运行态（不入 Git）
.evo-specs/.local/
```

### 2. `.rgignore`

```gitignore
# 避免代码搜索被本机便签与大体积证据噪音干扰
.evo-specs/.local/
```

### 3. `.evo-specs/config.json`（可选，以下为默认值）

```json
{
  "default_branch": "main",
  "branch_prefix": "temp/",
  "require_no_ff": true,
  "max_cycles": 3,
  "human_gate_mode": "quote"
}
```

- `human_gate_mode` 支持 `"quote"`（默认 H2：强制显式 `--human-quote` 与 `YYYY-MM-DD`，记录 `tty` / `non_tty` 来源）或 `"tty"`（严格 H1：拒绝非交互终端并要求终端手动确认）。

## 运行测试

```bash
python -m unittest discover -s tests -v
```
