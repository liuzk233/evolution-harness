"""Comprehensive test suite for evolution-harness v2 (eh.py).

Uses real temporary Git repositories and real `git worktree` instances.
Compatible with both `python -m unittest` and `pytest`.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import eh  # noqa: E402


def _force_remove_readonly(func, path, _exc_info):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed (rc={proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


class EhTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_base = Path(tempfile.mkdtemp(prefix="eh_v2_test_")).resolve()
        self.repo = self.tmp_base / "main-repo"
        self.repo.mkdir()
        self._init_git_repo(self.repo, default_branch="main")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_base, onerror=_force_remove_readonly)

    def _init_git_repo(self, path: Path, default_branch: str = "main") -> None:
        run_git(path, "init", "-b", default_branch)
        run_git(path, "config", "user.name", "Test User")
        run_git(path, "config", "user.email", "test@example.com")
        run_git(path, "config", "core.autocrlf", "false")
        (path / ".gitignore").write_text(".evo-specs/.local/\n", encoding="utf-8")
        (path / "README.md").write_text("# Target Repo\n", encoding="utf-8")
        run_git(path, "add", ".gitignore", "README.md")
        run_git(path, "commit", "-m", "chore: initial commit")

    def run_eh(
        self,
        *args: str,
        cwd: Path | None = None,
        stdin_is_tty: bool = False,
        input_responses: list[str] | None = None,
    ) -> tuple[int, str, str]:
        work_dir = cwd or self.repo
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        prev_cwd = Path.cwd()
        responses = iter(input_responses or [])

        class FakeStdin(io.StringIO):
            def isatty(self_inner) -> bool:
                return stdin_is_tty

        try:
            os.chdir(work_dir)
            with (
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
                mock.patch.object(sys, "stdin", FakeStdin("")),
                mock.patch("builtins.input", side_effect=lambda _p="": next(responses)),
            ):
                rc = eh.main(list(args))
        finally:
            os.chdir(prev_cwd)
        return rc, stdout_buf.getvalue(), stderr_buf.getvalue()

    def write_valid_spec(
        self,
        repo: Path,
        change_id: str,
        title: str = "Add Health Check",
        acs: list[str] | None = None,
        newline: str = "\n",
    ) -> Path:
        ac_lines = acs or [
            "- AC-01: GET /health returns HTTP 200 with JSON status ok.",
            "- AC-02: Unknown route returns HTTP 404 without stack trace.",
        ]
        content = (
            f"# {title}\n\n"
            "## Goal\n\nExpose health endpoint.\n\n"
            "## Acceptance Criteria\n\n"
            + "\n".join(ac_lines)
            + "\n\n## Plan\n\nImplement handler and unit test.\n"
        )
        content = content.replace("\n", newline)
        spec = repo / ".evo-specs" / "changes" / change_id / "spec.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_bytes(content.encode("utf-8"))
        return spec

    def write_local_note(
        self,
        main_repo: Path,
        change_id: str,
        filename: str,
        content: str,
    ) -> Path:
        note = main_repo / ".evo-specs" / ".local" / change_id / filename
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(content, encoding="utf-8")
        return note

    def commit_change(self, repo: Path, rel_path: str, content: str, message: str) -> str:
        target = repo / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-m", message)
        return run_git(repo, "rev-parse", "HEAD").stdout.strip()

    def setup_ready_for_eval(
        self,
        change_id: str = "add-health",
        title: str = "Add Health Check",
        repo: Path | None = None,
        main_repo: Path | None = None,
    ) -> str:
        r = repo or self.repo
        mr = main_repo or self.repo
        rc, _, err = self.run_eh("init", change_id, "--title", title, cwd=r)
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(r, change_id, title=title)
        rc, _, err = self.run_eh(
            "approve",
            change_id,
            "--human-quote",
            "同意按此契约实施",
            "--date",
            "2026-12-06",
            cwd=r,
        )
        self.assertEqual(rc, 0, err)
        run_git(r, "checkout", "-b", f"temp/{change_id}")
        sha = self.commit_change(r, "health.py", "def health(): return {'status': 'ok'}\n", "feat: add health")
        self.write_local_note(mr, change_id, "generator.md", "Implemented health endpoint; tradeoff: minimal dict.")
        rc, _, err = self.run_eh("handoff", change_id, "--stage", "generator", "--status", "ready", cwd=r)
        self.assertEqual(rc, 0, err)
        return sha

    # 1. Full forward & backward lifecycle + status echo + B1 close + eh show + ID reuse guard
    def test_full_lifecycle_close_show_and_id_reuse(self) -> None:
        cid = "add-health"
        sha = self.setup_ready_for_eval(cid, title="新增健康检查接口")

        # Verify status output echoes human_quote, date, source at the top
        rc, out, err = self.run_eh("status", cid)
        self.assertEqual(rc, 0, err)
        top_block = "\n".join(out.splitlines()[:6])
        self.assertIn("同意按此契约实施", top_block)
        self.assertIn("2026-12-06", top_block)
        self.assertIn("non_tty", top_block)

        # Evaluator PASS -> acceptance
        self.write_local_note(
            self.repo,
            cid,
            "evaluator.md",
            "- AC-01: Verified 200 ok independently.\n- AC-02: Verified 404 handling.\n",
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)

        # Human ACCEPTED -> ready_to_close
        self.write_local_note(self.repo, cid, "acceptance.md", "Checked real endpoint; looks good.")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "验收通过，可以合入主干",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)

        # Status --json reflects latest human gate (accept)
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        data = json.loads(out)
        self.assertEqual(data["stage"], "ready_to_close")
        self.assertEqual(data["implementation_commit"], sha)
        self.assertEqual(data["latest_human_gate"]["human_quote"], "验收通过，可以合入主干")
        self.assertEqual(data["latest_human_gate"]["date"], "2026-12-07")
        self.assertEqual(data["latest_human_gate"]["source"], "non_tty")

        # Merge with --no-ff on main
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")
        merge_sha = run_git(self.repo, "rev-parse", "HEAD").stdout.strip()

        # Close with --delete-branch (default cleans .local/<id>/)
        rc, out, err = self.run_eh("close", cid, "--delete-branch")
        self.assertEqual(rc, 0, err)
        self.assertIn("does not auto-commit", out)

        # Verify eh close did NOT auto-commit
        self.assertEqual(run_git(self.repo, "rev-parse", "HEAD").stdout.strip(), merge_sha)
        self.assertFalse((self.repo / ".evo-specs" / "changes" / cid).exists())
        self.assertFalse((self.repo / ".evo-specs" / ".local" / cid).exists())

        # Branch deleted safely
        br = run_git(self.repo, "branch", "--list", f"temp/{cid}").stdout.strip()
        self.assertEqual(br, "")

        # closed.tsv contents
        ledger = (self.repo / ".evo-specs" / "closed.tsv").read_text(encoding="utf-8")
        lines = ledger.splitlines()
        self.assertEqual(lines[0], "change_id\taccepted_date\tmerge_sha\tsummary")
        self.assertEqual(lines[1], f"{cid}\t2026-12-07\t{merge_sha}\t新增健康检查接口")

        # Manual commit of close
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", f"chore: close {cid}")

        # eh show restores approved spec.md from merge_sha
        rc, shown, err = self.run_eh("show", cid)
        self.assertEqual(rc, 0, err)
        self.assertIn("# 新增健康检查接口", shown)
        self.assertIn("AC-01:", shown)
        self.assertIn("AC-02:", shown)

        # Prevent ID reuse after close
        rc, _, err = self.run_eh("init", cid, "--title", "Duplicate")
        self.assertNotEqual(rc, 0)
        self.assertIn("closed.tsv", err)

    # 2. Backward transitions: FAIL_PLAN and REJECTED_PLAN -> planner_draft -> re-approve
    def test_fail_plan_and_rejected_plan_transitions(self) -> None:
        cid = "plan-rev"
        self.setup_ready_for_eval(cid)
        self.write_local_note(
            self.repo,
            cid,
            "evaluator.md",
            "- AC-01: Contradicts requirements.\n- AC-02: Contradicts requirements.\n",
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_PLAN")
        self.assertEqual(rc, 0, err)

        state = json.loads((self.repo / ".evo-specs" / ".local" / cid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["stage"], "planner_draft")
        self.assertEqual(state["revision"], 1)

        # Revise spec and re-approve on temp/<id>
        self.write_valid_spec(self.repo, cid, title="Plan Rev 2")
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "修订契约批准", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)
        state = json.loads((self.repo / ".evo-specs" / ".local" / cid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["revision"], 2)
        self.assertEqual(state["cycle"], 1)
        self.assertEqual(state["stage"], "generator")
        self.assertIsNone(state["implementation_commit"])
        self.assertIsNone(state["eval_verdict"])

        # Commit updated spec + code, pass eval, then REJECTED_PLAN in acceptance
        self.commit_change(self.repo, "v2.py", "x = 2\n", "feat: rev2")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)
        self.write_local_note(self.repo, cid, "acceptance.md", "Direction needs rethinking.")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "REJECTED_PLAN",
            "--human-quote",
            "需求方向要调整，回规划",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)
        state = json.loads((self.repo / ".evo-specs" / ".local" / cid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["stage"], "planner_draft")

    # 3. Line ending normalization (\r\n vs \n) and AC tamper interception
    def test_spec_newline_normalization_and_tamper_detection(self) -> None:
        cid = "crlf-test"
        rc, _, err = self.run_eh("init", cid, "--title", "CRLF Test")
        self.assertEqual(rc, 0, err)
        spec_path = self.write_valid_spec(self.repo, cid, title="CRLF Test", newline="\n")

        rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)

        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        # Rewrite spec.md with CRLF line endings — exact same logical content!
        self.write_valid_spec(self.repo, cid, title="CRLF Test", newline="\r\n")
        self.commit_change(self.repo, "app.py", "pass\n", "feat: crlf spec commit")
        self.write_local_note(self.repo, cid, "generator.md", "Done.")

        # Must NOT false-alarm on CRLF!
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["spec_matches"])

        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)

        # Now silently tamper with AC-01 in spec.md
        tampered = spec_path.read_text(encoding="utf-8").replace("HTTP 200", "HTTP 201")
        spec_path.write_text(tampered, encoding="utf-8")
        run_git(self.repo, "add", str(spec_path))
        run_git(self.repo, "commit", "-m", "sneaky: alter AC")

        # Status flags spec mismatch and HEAD drift
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertFalse(st["spec_matches"])
        self.assertFalse(st["healthy"])

        # Even if tampered in working tree at exact commit, evaluator handoff rejects
        run_git(self.repo, "reset", "--hard", "HEAD~1")
        spec_path.write_text(tampered, encoding="utf-8")
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertNotEqual(rc, 0)
        self.assertIn("planner_sha256 mismatch", err)

    # 4. AC coverage gap interception in evaluator.md
    def test_evaluator_missing_ac_coverage_rejected(self) -> None:
        cid = "ac-gap"
        self.setup_ready_for_eval(cid)
        # Only mentions AC-01, omits AC-02
        self.write_local_note(self.repo, cid, "evaluator.md", "AC-01 passed completely.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertNotEqual(rc, 0)
        self.assertIn("AC-02", err)

    # 5. 3-cycle auto-block vs human REJECTED_FIX override
    def test_three_cycle_auto_block_vs_human_rejected_fix(self) -> None:
        # Part A: Automatic 3-cycle FAIL_FIXABLE blocks on cycle 3
        cid_auto = "auto-block"
        self.setup_ready_for_eval(cid_auto)
        self.write_local_note(self.repo, cid_auto, "evaluator.md", "- AC-01: failed\n- AC-02: ok\n")

        # Cycle 1 -> FAIL_FIXABLE -> generator cycle 2
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")
        self.assertEqual(rc, 0, err)
        # Cycle 2 -> generator ready -> FAIL_FIXABLE -> generator cycle 3
        self.commit_change(self.repo, "fix2.py", "v = 2\n", "fix: cycle 2")
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")
        self.assertEqual(rc, 0, err)
        # Cycle 3 -> generator ready -> FAIL_FIXABLE -> BLOCKED!
        self.commit_change(self.repo, "fix3.py", "v = 3\n", "fix: cycle 3")
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")
        self.assertEqual(rc, 0, err)

        state = json.loads((self.repo / ".evo-specs" / ".local" / cid_auto / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["stage"], "blocked")
        self.assertEqual(state["cycle"], 3)

        # Generator CANNOT bypass 3-cycle auto-block with --status ready
        self.commit_change(self.repo, "fix4.py", "v = 4\n", "fix: attempt bypass")
        rc, _, err = self.run_eh("handoff", cid_auto, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)
        self.assertIn("cycle limit", err.lower())

        # Part B: Human REJECTED_FIX on cycle 3 allows cycle 4 (> max_cycles)
        run_git(self.repo, "checkout", "main")
        cid_human = "human-override"
        self.setup_ready_for_eval(cid_human)
        self.write_local_note(self.repo, cid_human, "evaluator.md", "- AC-01: checked.\n- AC-02: checked.\n")

        for c in (2, 3):
            rc, _, err = self.run_eh("handoff", cid_human, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")
            self.assertEqual(rc, 0, err)
            self.commit_change(self.repo, f"c{c}.py", f"c = {c}\n", f"fix: cycle {c}")
            rc, _, err = self.run_eh("handoff", cid_human, "--stage", "generator", "--status", "ready")
            self.assertEqual(rc, 0, err)

        # Cycle 3 PASS -> acceptance
        rc, _, err = self.run_eh("handoff", cid_human, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)
        self.write_local_note(self.repo, cid_human, "acceptance.md", "Found UI edge defect.")

        # Human REJECTED_FIX -> cycle 4 (> max_cycles=3)
        rc, _, err = self.run_eh(
            "accept",
            cid_human,
            "--decision",
            "REJECTED_FIX",
            "--human-quote",
            "按钮文案不对，再修一轮",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)

        # Status confirms cycle 4 is healthy and human-authorized
        rc, out, err = self.run_eh("status", cid_human, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["cycle"], 4)
        self.assertTrue(st["human_authorized_cycle"])
        self.assertTrue(st["healthy"])

        # Generator handoff on cycle 4 SUCCEEDS (not locked out by automatic max_cycles=3)
        self.commit_change(self.repo, "c4.py", "c = 4\n", "fix: human requested fix")
        rc, _, err = self.run_eh("handoff", cid_human, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)

        # Evaluator PASS on cycle 4 -> acceptance -> ACCEPTED
        rc, _, err = self.run_eh("handoff", cid_human, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)
        rc, _, err = self.run_eh(
            "accept",
            cid_human,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "这轮修好了，通过",
            "--date",
            "2026-12-08",
        )
        self.assertEqual(rc, 0, err)

    # 6. Both unblock paths from `blocked`
    def test_blocked_two_unblock_paths(self) -> None:
        # Path 1: External blocker resolved -> commit new code -> generator handoff --status ready
        cid1 = "unblock-external"
        rc, _, err = self.run_eh("init", cid1, "--title", "External Blocker")
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(self.repo, cid1)
        rc, _, err = self.run_eh("approve", cid1, "--human-quote", "Go", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)
        run_git(self.repo, "checkout", "-b", f"temp/{cid1}")
        self.commit_change(self.repo, "part1.py", "a = 1\n", "wip: partial")
        self.write_local_note(self.repo, cid1, "generator.md", "Blocked by upstream API outage.")

        rc, _, err = self.run_eh("handoff", cid1, "--stage", "generator", "--status", "blocked")
        self.assertEqual(rc, 0, err)
        st = json.loads((self.repo / ".evo-specs" / ".local" / cid1 / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "blocked")

        # Blocker resolved -> commit new code -> ready
        self.commit_change(self.repo, "part2.py", "b = 2\n", "feat: complete after unblock")
        rc, _, err = self.run_eh("handoff", cid1, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)
        st = json.loads((self.repo / ".evo-specs" / ".local" / cid1 / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "evaluator")

        # Path 2: Evaluator BLOCKED -> revise spec -> eh approve unblocks with revision+1, cycle=1
        self.write_local_note(
            self.repo,
            cid1,
            "evaluator.md",
            "- AC-01: blocked by missing secret.\n- AC-02: blocked by missing secret.\n",
        )
        rc, _, err = self.run_eh("handoff", cid1, "--stage", "evaluator", "--verdict", "BLOCKED")
        self.assertEqual(rc, 0, err)
        st = json.loads((self.repo / ".evo-specs" / ".local" / cid1 / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "blocked")

        self.write_valid_spec(self.repo, cid1, title="Revised Contract Without Secret")
        rc, _, err = self.run_eh(
            "approve",
            cid1,
            "--human-quote",
            "改契约绕过外部依赖，重新批准",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)
        st = json.loads((self.repo / ".evo-specs" / ".local" / cid1 / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["revision"], 2)
        self.assertEqual(st["cycle"], 1)
        self.assertIsNone(st["implementation_commit"])

    # 7. HEAD drift interception in evaluator and acceptance
    def test_head_drift_intercepted(self) -> None:
        cid = "head-drift"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")

        # Add extra commit after generator handoff -> HEAD drifts!
        self.commit_change(self.repo, "extra.py", "drift = True\n", "chore: extra commit")
        rc, out, _ = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0)
        self.assertFalse(json.loads(out)["head_matches"])

        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertNotEqual(rc, 0)
        self.assertIn("HEAD drift", err)

        # Reset back to implementation_commit, pass eval, then drift again before accept
        run_git(self.repo, "reset", "--hard", "HEAD~1")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)

        self.write_local_note(self.repo, cid, "acceptance.md", "Looks ok.")
        self.commit_change(self.repo, "extra2.py", "drift = 2\n", "chore: drift before accept")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "OK",
            "--date",
            "2026-12-06",
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("HEAD drift", err)

    # 8. Fast-forward & squash merge rejected when require_no_ff=true; keep-local & show ^2 fallback
    def test_no_ff_enforcement_and_show_second_parent_fallback(self) -> None:
        cid = "noff-check"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)
        self.write_local_note(self.repo, cid, "acceptance.md", "Accepted.")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "合入吧",
            "--date",
            "2026-12-06",
        )
        self.assertEqual(rc, 0, err)

        run_git(self.repo, "checkout", "main")
        main_before = run_git(self.repo, "rev-parse", "HEAD").stdout.strip()

        # Attempt 1: fast-forward merge -> MUST BE REJECTED
        run_git(self.repo, "merge", "--ff-only", f"temp/{cid}")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("require_no_ff", err)

        # Attempt 1b: fast-forward + unrelated later merge -> STILL REJECTED
        run_git(self.repo, "checkout", "-b", "temp/unrelated")
        self.commit_change(self.repo, "unrelated.txt", "hi\n", "chore: unrelated")
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", "temp/unrelated", "-m", "Merge unrelated")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("require_no_ff", err)

        # Reset main and Attempt 2: squash merge -> MUST BE REJECTED
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--squash", f"temp/{cid}")
        run_git(self.repo, "commit", "-m", "squash merge")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("ancestor", err)

        # Reset main and Attempt 3: merge commit that deletes spec.md -> MUST BE REJECTED
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--no-ff", "--no-commit", f"temp/{cid}")
        run_git(self.repo, "rm", "-rf", f".evo-specs/changes/{cid}")
        run_git(self.repo, "commit", "-m", f"Merge --no-ff temp/{cid} without spec")

        rc, _, err = self.run_eh("close", cid, "--keep-local")
        self.assertNotEqual(rc, 0)
        self.assertIn("require_no_ff", err)

        # Reset main and Attempt 4: genuine --no-ff merge preserving approved spec.md -> SUCCEEDS
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge --no-ff temp/{cid}")

        rc, _, err = self.run_eh("close", cid, "--keep-local")
        self.assertEqual(rc, 0, err)
        # --keep-local preserved .local/<id>/
        self.assertTrue((self.repo / ".evo-specs" / ".local" / cid / "state.json").exists())

        # eh show restores exact approved spec.md directly from merge_sha!
        rc, shown, err = self.run_eh("show", cid)
        self.assertEqual(rc, 0, err)
        self.assertIn("AC-01:", shown)
        self.assertIn("AC-02:", shown)

    # 9. eh adopt fallback when spec.md exists on branch without local state.json
    def test_adopt_reconstructs_local_state(self) -> None:
        cid = "adopted-chg"
        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        self.write_valid_spec(self.repo, cid, title="Adopted Feature")
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", "docs: add spec on another machine")

        # status reports unadopted
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["stage"], "unadopted")

        # adopt creates local state.json
        rc, _, err = self.run_eh("adopt", cid)
        self.assertEqual(rc, 0, err)
        state_path = self.repo / ".evo-specs" / ".local" / cid / "state.json"
        self.assertTrue(state_path.exists())
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["schema_version"], 2)
        self.assertEqual(st["title"], "Adopted Feature")
        self.assertEqual(st["stage"], "planner_draft")

        # Second adopt refuses to overwrite
        rc, _, err = self.run_eh("adopt", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("already exists", err)

        # Approve now succeeds smoothly
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "接管后重新批准", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)

    # 10. Multi-worktree shares single .evo-specs/.local/ under main repo root
    def test_multi_worktree_shares_local_state(self) -> None:
        cid = "wt-shared"
        wt_path = self.tmp_base / "linked-wt"

        # Init & approve on main worktree
        rc, _, err = self.run_eh("init", cid, "--title", "Worktree Shared", cwd=self.repo)
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(self.repo, cid, title="Worktree Shared")
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", "docs: init spec")
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06", cwd=self.repo)
        self.assertEqual(rc, 0, err)

        # Create real linked worktree on temp/<id>
        run_git(self.repo, "worktree", "add", "-b", f"temp/{cid}", str(wt_path))

        # Implement, handoff, evaluate, accept ENTIRELY inside linked worktree
        self.commit_change(wt_path, "wt_feat.py", "ok = True\n", "feat: implement in worktree")
        # Write notes to main repo's .local/ (the shared location!)
        self.write_local_note(self.repo, cid, "generator.md", "Built in linked worktree.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=wt_path)
        self.assertEqual(rc, 0, err)

        # Verify linked worktree did NOT create a split-brain .local directory
        self.assertFalse((wt_path / ".evo-specs" / ".local").exists())
        self.assertTrue((self.repo / ".evo-specs" / ".local" / cid / "state.json").exists())

        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS", cwd=wt_path)
        self.assertEqual(rc, 0, err)

        self.write_local_note(self.repo, cid, "acceptance.md", "Verified in worktree.")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "worktree 验收通过",
            "--date",
            "2026-12-07",
            cwd=wt_path,
        )
        self.assertEqual(rc, 0, err)

        # Main worktree immediately sees ready_to_close without any manual sync!
        rc, out, err = self.run_eh("status", cid, "--json", cwd=self.repo)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["stage"], "ready_to_close")

        # Merge and close from main worktree
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")
        rc, _, err = self.run_eh("close", cid, cwd=self.repo)
        self.assertEqual(rc, 0, err)
        self.assertFalse((self.repo / ".evo-specs" / ".local" / cid).exists())

        # Clean up linked worktree before tearDown
        run_git(self.repo, "worktree", "remove", "--force", str(wt_path))

    # 11. H2 missing args rejection & H1 non-interactive rejection + interactive confirmation
    def test_human_gate_h2_and_h1(self) -> None:
        cid = "gate-test"
        rc, _, err = self.run_eh("init", cid, "--title", "Gate Test")
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(self.repo, cid)

        # H2 (default quote mode): missing quote, blank quote, missing date, bad date all fail
        for bad_args in (
            ("approve", cid, "--date", "2026-12-06"),
            ("approve", cid, "--human-quote", "   ", "--date", "2026-12-06"),
            ("approve", cid, "--human-quote", "OK"),
            ("approve", cid, "--human-quote", "OK", "--date", "2026/12/06"),
            ("approve", cid, "--human-quote", "OK", "--date", "2026-02-30"),
        ):
            rc, _, err = self.run_eh(*bad_args)
            self.assertNotEqual(rc, 0, f"Expected failure for {bad_args}")

        # Switch to H1 (tty mode) via committed config.json on default_branch
        (self.repo / ".evo-specs" / "config.json").write_text(
            json.dumps({"human_gate_mode": "tty"}), encoding="utf-8"
        )
        run_git(self.repo, "add", ".evo-specs/config.json")
        run_git(self.repo, "commit", "-m", "chore: enable H1 tty human gate")

        # Non-interactive terminal MUST be rejected
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "Agree",
            "--date",
            "2026-12-06",
            stdin_is_tty=False,
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("tty", err.lower())

        # Interactive terminal answering 'no' rejected
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "Agree",
            "--date",
            "2026-12-06",
            stdin_is_tty=True,
            input_responses=["no"],
        )
        self.assertNotEqual(rc, 0)

        # Interactive terminal answering 'yes' succeeds and records source='tty'
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "终端亲手确认批准",
            "--date",
            "2026-12-06",
            stdin_is_tty=True,
            input_responses=["yes"],
        )
        self.assertEqual(rc, 0, err)
        rc, out, _ = self.run_eh("status", cid, "--json")
        self.assertEqual(json.loads(out)["latest_human_gate"]["source"], "tty")

        # Advance to acceptance and verify H1 also guards `eh accept`
        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        self.commit_change(self.repo, "gate.py", "x = 1\n", "feat: gate")
        self.write_local_note(self.repo, cid, "generator.md", "Done.")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "Checked.")

        # Non-tty accept rejected under H1
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "OK",
            "--date",
            "2026-12-07",
            stdin_is_tty=False,
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("tty", err.lower())

        # Interactive tty accept succeeds
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "终端确认验收",
            "--date",
            "2026-12-07",
            stdin_is_tty=True,
            input_responses=["yes"],
        )
        self.assertEqual(rc, 0, err)

    # 12. Custom .evo-specs/config.json overrides
    def test_custom_config_overrides(self) -> None:
        custom_repo = self.tmp_base / "custom-repo"
        custom_repo.mkdir()
        self._init_git_repo(custom_repo, default_branch="trunk")
        cfg_path = custom_repo / ".evo-specs" / "config.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(
            json.dumps(
                {
                    "default_branch": "trunk",
                    "branch_prefix": "chg/",
                    "require_no_ff": False,
                    "max_cycles": 2,
                    "human_gate_mode": "quote",
                }
            ),
            encoding="utf-8",
        )
        run_git(custom_repo, "add", "-A")
        run_git(custom_repo, "commit", "-m", "chore: add custom eh config")

        cid = "custom-flow"
        self.assertEqual(self.run_eh("init", cid, "--title", "Custom Flow", cwd=custom_repo)[0], 0)
        self.write_valid_spec(custom_repo, cid)
        self.assertEqual(
            self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06", cwd=custom_repo)[0],
            0,
        )

        # Branch prefix is chg/, so temp/<id> must be rejected
        run_git(custom_repo, "checkout", "-b", f"temp/{cid}")
        self.commit_change(custom_repo, "a.py", "a = 1\n", "feat: wrong branch")
        self.write_local_note(custom_repo, cid, "generator.md", "Done.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=custom_repo)
        self.assertNotEqual(rc, 0)
        self.assertIn(f"chg/{cid}", err)

        # Rename branch to chg/<id>
        run_git(custom_repo, "branch", "-m", f"chg/{cid}")
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=custom_repo)[0],
            0,
        )

        # max_cycles=2: cycle 1 FAIL_FIXABLE -> cycle 2; cycle 2 FAIL_FIXABLE -> blocked!
        self.write_local_note(custom_repo, cid, "evaluator.md", "- AC-01: fail\n- AC-02: ok\n")
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE", cwd=custom_repo)[0],
            0,
        )
        self.commit_change(custom_repo, "b.py", "b = 2\n", "fix: cycle 2")
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=custom_repo)[0],
            0,
        )
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE", cwd=custom_repo)[0],
            0,
        )
        st = json.loads((custom_repo / ".evo-specs" / ".local" / cid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "blocked")
        self.assertEqual(st["cycle"], 2)

        # Re-approve, pass on cycle 1, accept, and fast-forward merge into trunk (allowed since require_no_ff=False)
        self.assertEqual(
            self.run_eh("approve", cid, "--human-quote", "Re-ok", "--date", "2026-12-07", cwd=custom_repo)[0],
            0,
        )
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=custom_repo)[0],
            0,
        )
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS", cwd=custom_repo)[0],
            0,
        )
        self.write_local_note(custom_repo, cid, "acceptance.md", "OK.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "Ship",
                "--date",
                "2026-12-07",
                cwd=custom_repo,
            )[0],
            0,
        )
        run_git(custom_repo, "checkout", "trunk")
        run_git(custom_repo, "merge", "--ff-only", f"chg/{cid}")
        rc, _, err = self.run_eh("close", cid, cwd=custom_repo)
        self.assertEqual(rc, 0, err)

    # 13. Placeholder / missing AC / dirty tree / real subprocess invocation
    def test_validation_guards_and_cli_subprocess(self) -> None:
        cid = "guards"
        # Real subprocess invocation of eh.py
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "eh.py"), "init", cid, "--title", "Guard Test"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        # Approving unmodified skeleton (with <TODO>) fails
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")
        self.assertNotEqual(rc, 0)
        self.assertIn("placeholder", err.lower())

        # Spec without any numbered AC fails
        spec = self.repo / ".evo-specs" / "changes" / cid / "spec.md"
        spec.write_text("# Guard Test\n\nNo acceptance criteria here.\n", encoding="utf-8")
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")
        self.assertNotEqual(rc, 0)
        self.assertIn("AC", err)

        # Valid spec approves cleanly
        self.write_valid_spec(self.repo, cid)
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)

        # Dirty tree blocks generator handoff
        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        (self.repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
        self.write_local_note(self.repo, cid, "generator.md", "Done.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)
        self.assertIn("clean", err.lower())

    # --- Adversarial Audit Regression Tests (6 Blocking Defects + 4 Suggestions) ---

    # Defect 1: AC parsing & evaluator coverage bypass (HTML comments, fenced blocks, bare ACs)
    def test_defect1_ac_parsing_and_evaluator_coverage_bypass(self) -> None:
        cid = "ac-bypass"
        rc, _, err = self.run_eh("init", cid, "--title", "AC Bypass Guard")
        self.assertEqual(rc, 0, err)
        spec_path = self.repo / ".evo-specs" / "changes" / cid / "spec.md"

        invalid_specs = [
            # Fake AC inside HTML comment
            "# AC Bypass\n\n<!--\n- AC-01: hidden in comment\n-->\n",
            # Fake AC inside fenced code block
            "# AC Bypass\n\n```markdown\n- AC-01: hidden in fence\n```\n",
            # AC mentioned only in prose, not a structured visible item
            "# AC Bypass\n\nWe will probably verify AC-01 later.\n",
            # AC list item whose description is hidden in HTML comment
            "# AC Bypass\n\n- AC-01: <!-- hidden description -->\n",
            # Empty heading AC with no body
            "# AC Bypass\n\n### AC-01\n\n### Next Section\nNothing.\n",
        ]
        for idx, bad_spec in enumerate(invalid_specs):
            spec_path.write_text(bad_spec, encoding="utf-8")
            rc, _, err = self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")
            self.assertNotEqual(rc, 0, f"Invalid spec #{idx} unexpectedly approved")

        # Valid visible list item + heading with body -> approves cleanly
        spec_path.write_text(
            "# AC Bypass\n\n"
            "<!-- - AC-99: commented out AC must NOT be required -->\n"
            "```md\n- AC-98: code example AC must NOT be required\n```\n"
            "- AC-01: Health returns HTTP 200.\n\n"
            "### AC-02\n"
            "Unknown path returns HTTP 404.\n",
            encoding="utf-8",
        )
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "批准有效契约", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)

        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        self.commit_change(self.repo, "svc.py", "ok = True\n", "feat: svc")
        self.write_local_note(self.repo, cid, "generator.md", "Implemented.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)

        # Adversarial evaluator.md attempts must all be rejected
        bad_evals = [
            "<!-- - AC-01: PASS\n- AC-02: PASS -->\nJust prose.\n",
            "```\n- AC-01: PASS\n- AC-02: PASS\n```\nJust prose.\n",
            "AC-01\nAC-02\n",
            "- AC-01:\n- AC-02:\n",
            "AC-01, AC-02\n",
            "- AC-01: <!-- hidden verdict -->\n- AC-02: Verified 404.\n",
            "### AC-01\n### AC-02\nVerified 404.\n",
            "| AC-01 | |\n| AC-02 | PASS |\n",
        ]
        for idx, bad_eval in enumerate(bad_evals):
            self.write_local_note(self.repo, cid, "evaluator.md", bad_eval)
            rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
            self.assertNotEqual(rc, 0, f"Adversarial evaluator.md #{idx} unexpectedly accepted")

        # Valid visible per-AC entries with non-empty conclusions (and AC-99/AC-98 NOT required) -> succeeds
        self.write_local_note(
            self.repo,
            cid,
            "evaluator.md",
            "- AC-01: PASS - curl /health returned 200.\n"
            "### AC-02\n"
            "PASS: curl /missing returned 404.\n",
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)

    # Defect 2: Cross-worktree H1/H2 & config inconsistency bypass blocked
    def test_defect2_cross_worktree_config_and_h1_bypass_blocked(self) -> None:
        cid = "cfg-sync"
        wt_old = self.tmp_base / "wt-old-h2"

        # Init change on main while default H2 ("quote") is active
        rc, _, err = self.run_eh("init", cid, "--title", "Config Sync", cwd=self.repo)
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(self.repo, cid, title="Config Sync")
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", "docs: add spec")

        # Create a linked worktree BEFORE main upgrades to H1 (tty)
        run_git(self.repo, "worktree", "add", "-b", f"temp/{cid}", str(wt_old))

        # Now main enables H1 (tty) and commits it on default_branch
        (self.repo / ".evo-specs" / "config.json").write_text(
            json.dumps({"human_gate_mode": "tty", "max_cycles": 2}), encoding="utf-8"
        )
        run_git(self.repo, "add", ".evo-specs/config.json")
        run_git(self.repo, "commit", "-m", "chore: enforce H1 tty mode on main")

        # Attempt to approve from old worktree (still lacking config.json -> H2 quote) MUST FAIL!
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "try H2 bypass",
            "--date",
            "2026-12-06",
            cwd=wt_old,
            stdin_is_tty=False,
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("Configuration mismatch", err)
        self.assertIn("human_gate_mode", err)

        # Even if main_root working tree has uncommitted config drift vs main tip, reject!
        (self.repo / ".evo-specs" / "config.json").write_text(
            json.dumps({"human_gate_mode": "quote", "max_cycles": 99}), encoding="utf-8"
        )
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "try local weaken",
            "--date",
            "2026-12-06",
            cwd=self.repo,
            stdin_is_tty=False,
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("Configuration mismatch", err)
        self.assertIn("default_branch", err)

        # Restore main_root config to match main tip; sync old worktree -> now H1 tty is enforced!
        run_git(self.repo, "checkout", "--", ".evo-specs/config.json")
        run_git(wt_old, "merge", "main", "-m", "chore: sync config from main")

        # Non-tty in synced worktree now properly blocked by H1 tty gate
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "try non-tty after sync",
            "--date",
            "2026-12-06",
            cwd=wt_old,
            stdin_is_tty=False,
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("tty", err.lower())

        # Interactive tty in synced worktree succeeds
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "终端批准",
            "--date",
            "2026-12-06",
            cwd=wt_old,
            stdin_is_tty=True,
            input_responses=["yes"],
        )
        self.assertEqual(rc, 0, err)

        run_git(self.repo, "worktree", "remove", "--force", str(wt_old))

    # Defect 3: --separate-git-dir main_root resolution & authoritative closed ledger across worktrees
    def test_defect3_separate_git_dir_and_authoritative_closed_ledger(self) -> None:
        ext_git_dir = self.tmp_base / "external-git-dir"
        sep_repo = self.tmp_base / "sep-main-repo"
        sep_wt = self.tmp_base / "sep-linked-wt"
        sep_repo.mkdir()

        run_git(sep_repo, "init", "-b", "main", "--separate-git-dir", str(ext_git_dir))
        run_git(sep_repo, "config", "user.name", "Test User")
        run_git(sep_repo, "config", "user.email", "test@example.com")
        run_git(sep_repo, "config", "core.autocrlf", "false")
        (sep_repo / ".gitignore").write_text(".evo-specs/.local/\n", encoding="utf-8")
        (sep_repo / "README.md").write_text("# Separate Git Dir Repo\n", encoding="utf-8")
        run_git(sep_repo, "add", ".gitignore", "README.md")
        run_git(sep_repo, "commit", "-m", "chore: init sep repo")

        cid = "sep-change"
        rc, _, err = self.run_eh("init", cid, "--title", "Separate Git Dir Test", cwd=sep_repo)
        self.assertEqual(rc, 0, err)
        self.write_valid_spec(sep_repo, cid, title="Separate Git Dir Test")
        run_git(sep_repo, "add", "-A")
        run_git(sep_repo, "commit", "-m", "docs: add spec")
        rc, _, err = self.run_eh(
            "approve", cid, "--human-quote", "同意", "--date", "2026-12-06", cwd=sep_repo
        )
        self.assertEqual(rc, 0, err)

        # Create linked worktree from --separate-git-dir repo
        run_git(sep_repo, "worktree", "add", "-b", f"temp/{cid}", str(sep_wt))

        # Verify both sep_repo and sep_wt resolve the EXACT SAME shared local_dir (zero split-brain!)
        rc_m, out_m, err_m = self.run_eh("status", cid, "--json", cwd=sep_repo)
        self.assertEqual(rc_m, 0, err_m)
        rc_w, out_w, err_w = self.run_eh("status", cid, "--json", cwd=sep_wt)
        self.assertEqual(rc_w, 0, err_w)
        shared_local_dir = Path(json.loads(out_m)["local_dir"])
        self.assertEqual(shared_local_dir, Path(json.loads(out_w)["local_dir"]))
        self.assertFalse((sep_wt / ".evo-specs" / ".local").exists())
        self.assertTrue((shared_local_dir / "state.json").exists())

        # Complete generator -> evaluator -> accept inside linked worktree
        self.commit_change(sep_wt, "sep.py", "x = 1\n", "feat: sep")
        (shared_local_dir / "generator.md").write_text(
            "Built in separate-git-dir worktree.", encoding="utf-8"
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=sep_wt)
        self.assertEqual(rc, 0, err)

        # Verify linked worktree still never created a split-brain .local/
        self.assertFalse((sep_wt / ".evo-specs" / ".local").exists())

        (shared_local_dir / "evaluator.md").write_text(
            "- AC-01: ok\n- AC-02: ok\n", encoding="utf-8"
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS", cwd=sep_wt)
        self.assertEqual(rc, 0, err)
        (shared_local_dir / "acceptance.md").write_text("Accepted.", encoding="utf-8")
        rc, _, err = self.run_eh(
            "accept",
            cid,
            "--decision",
            "ACCEPTED",
            "--human-quote",
            "通过",
            "--date",
            "2026-12-07",
            cwd=sep_wt,
        )
        self.assertEqual(rc, 0, err)

        # Merge and close on main (commit closed.tsv on main, while sep_wt stays on stale branch!)
        run_git(sep_repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")
        rc, _, err = self.run_eh("close", cid, cwd=sep_repo)
        self.assertEqual(rc, 0, err)
        run_git(sep_repo, "add", "-A")
        run_git(sep_repo, "commit", "-m", f"chore: close {cid}")

        # In stale sep_wt (which still has spec.md and no closed.tsv!), authoritative ledger MUST win:
        self.assertTrue((sep_wt / ".evo-specs" / "changes" / cid / "spec.md").exists())
        self.assertFalse((sep_wt / ".evo-specs" / "closed.tsv").exists())

        rc, out, err = self.run_eh("status", cid, "--json", cwd=sep_wt)
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["stage"], "closed")
        self.assertTrue(st["healthy"])

        # Stale worktree MUST NOT be able to adopt, init, or approve the closed change
        rc, _, err = self.run_eh("adopt", cid, cwd=sep_wt)
        self.assertNotEqual(rc, 0)
        self.assertIn("closed.tsv", err)

        rc, _, err = self.run_eh("init", cid, "--title", "Reopen", cwd=sep_wt)
        self.assertNotEqual(rc, 0)
        self.assertIn("closed.tsv", err)

        rc, _, err = self.run_eh(
            "approve", cid, "--human-quote", "Reopen", "--date", "2026-12-08", cwd=sep_wt
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("closed.tsv", err)

        # eh show works even from the stale worktree via authoritative ledger
        rc, shown, err = self.run_eh("show", cid, cwd=sep_wt)
        self.assertEqual(rc, 0, err)
        self.assertIn("Separate Git Dir Test", shown)

        run_git(sep_repo, "worktree", "remove", "--force", str(sep_wt))

    # Defect 4: Side-branch merge, squash + -s ours, direct -s ours, and altered spec in merge rejected
    def test_defect4_no_ff_side_branch_and_squash_s_ours_rejected(self) -> None:
        cid = "merge-bypass"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "OK.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "验收通过",
                "--date",
                "2026-12-06",
            )[0],
            0,
        )

        run_git(self.repo, "checkout", "main")
        main_before = run_git(self.repo, "rev-parse", "HEAD").stdout.strip()

        # Bypass Attempt A: side-branch (integration) indirect --no-ff merge
        run_git(self.repo, "checkout", "-b", "integration")
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", "Merge into integration")
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", "integration", "-m", "Merge integration into main")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("require_no_ff", err)

        # Bypass Attempt B: squash merge + -s ours fake no-ff merge
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--squash", f"temp/{cid}")
        run_git(self.repo, "commit", "-m", "squash temp branch")
        run_git(self.repo, "merge", "--no-ff", "-s", "ours", f"temp/{cid}", "-m", "fake ours merge")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("ours", err.lower())

        # Bypass Attempt C: direct -s ours empty merge
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--no-ff", "-s", "ours", f"temp/{cid}", "-m", "direct ours")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("ours", err.lower())

        # Bypass Attempt D: alter spec.md inside merge commit
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--no-ff", "--no-commit", f"temp/{cid}")
        spec_file = self.repo / ".evo-specs" / "changes" / cid / "spec.md"
        spec_file.write_text(spec_file.read_text(encoding="utf-8") + "\nTampered!\n", encoding="utf-8")
        run_git(self.repo, "add", str(spec_file))
        run_git(self.repo, "commit", "-m", "merge with tampered spec")
        rc, _, err = self.run_eh("close", cid)
        self.assertNotEqual(rc, 0)
        self.assertIn("planner_sha256", err)

        # Genuine --no-ff merge directly onto main -> SUCCEEDS
        run_git(self.repo, "reset", "--hard", main_before)
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")
        rc, _, err = self.run_eh("close", cid)
        self.assertEqual(rc, 0, err)

    # Defect 5: Committed spec.md blob check across stages & exact byte output of `eh show`
    def test_defect5_committed_spec_verification_and_exact_show_bytes(self) -> None:
        # Part A: gitignored/uncommitted spec.md must be rejected at generator handoff
        cid_ign = "uncommitted-spec"
        (self.repo / ".gitignore").write_text(".evo-specs/.local/\n.evo-specs/changes/\n", encoding="utf-8")
        run_git(self.repo, "add", ".gitignore")
        run_git(self.repo, "commit", "-m", "chore: ignore changes dir")

        self.assertEqual(self.run_eh("init", cid_ign, "--title", "Ignored Spec")[0], 0)
        self.write_valid_spec(self.repo, cid_ign, title="Ignored Spec")
        self.assertEqual(
            self.run_eh("approve", cid_ign, "--human-quote", "OK", "--date", "2026-12-06")[0], 0
        )
        run_git(self.repo, "checkout", "-b", f"temp/{cid_ign}")
        self.commit_change(self.repo, "code.py", "a = 1\n", "feat: code without spec")
        self.write_local_note(self.repo, cid_ign, "generator.md", "Code committed, spec ignored.")
        rc, _, err = self.run_eh("handoff", cid_ign, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)
        self.assertIn("missing from Git commit", err)

        # Restore .gitignore on main for Part B
        run_git(self.repo, "checkout", "main")
        (self.repo / ".gitignore").write_text(".evo-specs/.local/\n", encoding="utf-8")
        run_git(self.repo, "add", ".gitignore")
        run_git(self.repo, "commit", "-m", "chore: restore gitignore")

        # Part B: Exact byte-for-byte output of `eh show` (CRLF + NO trailing newline)
        cid_exact = "exact-bytes"
        self.assertEqual(self.run_eh("init", cid_exact, "--title", "Exact Bytes")[0], 0)
        raw_spec_bytes = (
            b"# Exact Bytes\r\n\r\n"
            b"## AC\r\n\r\n"
            b"- AC-01: Preserve CRLF and no trailing newline"
        )
        spec_path = self.repo / ".evo-specs" / "changes" / cid_exact / "spec.md"
        spec_path.write_bytes(raw_spec_bytes)

        self.assertEqual(
            self.run_eh("approve", cid_exact, "--human-quote", "OK", "--date", "2026-12-06")[0], 0
        )
        run_git(self.repo, "checkout", "-b", f"temp/{cid_exact}")
        self.commit_change(self.repo, "exact.py", "v = 1\n", "feat: exact")
        self.write_local_note(self.repo, cid_exact, "generator.md", "Done.")
        self.assertEqual(
            self.run_eh("handoff", cid_exact, "--stage", "generator", "--status", "ready")[0], 0
        )
        self.write_local_note(self.repo, cid_exact, "evaluator.md", "- AC-01: PASS - verified.\n")
        self.assertEqual(
            self.run_eh("handoff", cid_exact, "--stage", "evaluator", "--verdict", "PASS")[0], 0
        )
        self.write_local_note(self.repo, cid_exact, "acceptance.md", "Looks good.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid_exact,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "OK",
                "--date",
                "2026-12-07",
            )[0],
            0,
        )
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid_exact}", "-m", f"Merge temp/{cid_exact}")
        self.assertEqual(self.run_eh("close", cid_exact)[0], 0)
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", f"chore: close {cid_exact}")

        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "eh.py"), "show", cid_exact],
            cwd=str(self.repo),
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(proc.stdout, raw_spec_bytes)

    # Defect 6: `close --delete-branch` preflight check & retryability when checked out in worktree
    def test_defect6_close_delete_branch_preflight_and_retryable(self) -> None:
        cid = "wt-del-guard"
        wt_path = self.tmp_base / "wt-checked-out"

        self.assertEqual(self.run_eh("init", cid, "--title", "Delete Branch Guard")[0], 0)
        self.write_valid_spec(self.repo, cid, title="Delete Branch Guard")
        run_git(self.repo, "add", "-A")
        run_git(self.repo, "commit", "-m", "docs: add spec")
        self.assertEqual(
            self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")[0], 0
        )
        run_git(self.repo, "worktree", "add", "-b", f"temp/{cid}", str(wt_path))
        self.commit_change(wt_path, "f.py", "x = 1\n", "feat: f")
        self.write_local_note(self.repo, cid, "generator.md", "Done.")
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready", cwd=wt_path)[0],
            0,
        )
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS", cwd=wt_path)[0],
            0,
        )
        self.write_local_note(self.repo, cid, "acceptance.md", "OK.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "OK",
                "--date",
                "2026-12-07",
                cwd=wt_path,
            )[0],
            0,
        )

        # Merge on main while wt_path STILL has temp/<cid> checked out!
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")

        # close --delete-branch MUST fail BEFORE mutating closed.tsv, spec.md, or .local/
        rc, _, err = self.run_eh("close", cid, "--delete-branch", cwd=self.repo)
        self.assertNotEqual(rc, 0)
        self.assertIn("worktree", err.lower())
        self.assertFalse((self.repo / ".evo-specs" / "closed.tsv").exists())
        self.assertTrue((self.repo / ".evo-specs" / "changes" / cid / "spec.md").exists())
        self.assertTrue((self.repo / ".evo-specs" / ".local" / cid / "state.json").exists())
        self.assertEqual(eh.get_dirty_entries(self.repo), [])

        # Remove linked worktree and retry `eh close --delete-branch` -> succeeds cleanly!
        run_git(self.repo, "worktree", "remove", "--force", str(wt_path))
        rc, _, err = self.run_eh("close", cid, "--delete-branch", cwd=self.repo)
        self.assertEqual(rc, 0, err)
        self.assertTrue((self.repo / ".evo-specs" / "closed.tsv").exists())
        self.assertFalse((self.repo / ".evo-specs" / "changes" / cid).exists())
        self.assertFalse((self.repo / ".evo-specs" / ".local" / cid).exists())
        self.assertEqual(run_git(self.repo, "branch", "--list", f"temp/{cid}").stdout.strip(), "")

    # Suggestion 1: Human-authorized extra cycle (cycle 4) hitting Evaluator BLOCKED stays resumable
    def test_suggestion1_human_authorized_cycle_after_blocked(self) -> None:
        cid = "auth-blocked"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")

        # Reach cycle 3 PASS -> acceptance
        for c in (2, 3):
            self.assertEqual(
                self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")[0],
                0,
            )
            self.commit_change(self.repo, f"f{c}.py", f"v = {c}\n", f"fix: c{c}")
            self.assertEqual(
                self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0
            )
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "Need one more fix.")

        # Human REJECTED_FIX unlocks cycle 4 (> max_cycles=3)
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "REJECTED_FIX",
                "--human-quote",
                "再修一轮",
                "--date",
                "2026-12-07",
            )[0],
            0,
        )
        self.commit_change(self.repo, "f4.py", "v = 4\n", "fix: c4")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0)

        # Evaluator returns BLOCKED on cycle 4 (external dependency outage)
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "BLOCKED")[0], 0
        )

        # Status and handoff MUST agree: cycle 4 remains human-authorized & resumable!
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["stage"], "blocked")
        self.assertEqual(st["cycle"], 4)
        self.assertTrue(st["human_authorized_cycle"])
        self.assertIn("--stage generator --status ready", st["next_action"])

        # Resolve external blocker and resume cycle 4 -> SUCCEEDS!
        self.commit_change(self.repo, "f4b.py", "v = 42\n", "fix: unblocked c4")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)

        # Now if Evaluator returns FAIL_FIXABLE on cycle 4, human override is consumed & blocked
        self.assertEqual(
            self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")[0], 0
        )
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["stage"], "blocked")
        self.assertFalse(st["human_authorized_cycle"])
        self.assertIn("eh approve", st["next_action"])
        self.assertNotIn("--stage generator --status ready", st["next_action"])

        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)

    # Suggestion 2: Schema, encoding (invalid UTF-8 / UTF-16), BOM-only notes, and file-occupied paths
    def test_suggestion2_robustness_schema_encoding_bom_and_path_collision(self) -> None:
        cid = "robust"
        self.assertEqual(self.run_eh("init", cid, "--title", "Robustness")[0], 0)
        self.write_valid_spec(self.repo, cid)
        self.assertEqual(
            self.run_eh("approve", cid, "--human-quote", "OK", "--date", "2026-12-06")[0], 0
        )
        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        self.commit_change(self.repo, "r.py", "x = 1\n", "feat: r")

        # 1. BOM + whitespace-only note must be rejected as empty
        gen_note = self.repo / ".evo-specs" / ".local" / cid / "generator.md"
        gen_note.write_bytes(b"\xef\xbb\xbf   \r\n\t ")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)
        self.assertIn("empty", err.lower())

        # 2. Invalid UTF-8 / UTF-16LE note -> clean EhError with path, zero traceback
        gen_note.write_bytes("hello".encode("utf-16"))
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertNotEqual(rc, 0)
        self.assertIn("UTF-8", err)
        self.assertIn("generator.md", err)

        # 3. Corrupted state.json schema/types -> clean EhError with path, zero traceback
        state_path = self.repo / ".evo-specs" / ".local" / cid / "state.json"
        orig_state = json.loads(state_path.read_text(encoding="utf-8"))

        bad_states = [
            "not valid json",
            "[]",
            json.dumps({**orig_state, "cycle": "2"}),
            json.dumps({**orig_state, "cycle": True}),
            json.dumps({**orig_state, "stage": "invented_stage"}),
            json.dumps({**orig_state, "events": "not-a-list"}),
            json.dumps({**orig_state, "events": [123]}),
            json.dumps({**orig_state, "planner_sha256": "not-a-sha"}),
        ]
        for idx, payload in enumerate(bad_states):
            state_path.write_text(payload, encoding="utf-8")
            rc, _, err = self.run_eh("status", cid)
            self.assertEqual(rc, 1, f"Corrupt state #{idx} did not return rc=1")
            self.assertIn("ERROR:", err)
            self.assertIn("state.json", err)

        # UTF-16 state.json -> clean EhError
        state_path.write_bytes(json.dumps(orig_state).encode("utf-16"))
        rc, _, err = self.run_eh("status", cid)
        self.assertEqual(rc, 1)
        self.assertIn("UTF-8", err)
        self.assertIn("state.json", err)

        # 4. `.evo-specs` occupied by a regular file in a fresh repo -> clean EhError
        collision_repo = self.tmp_base / "collision-repo"
        collision_repo.mkdir()
        self._init_git_repo(collision_repo)
        (collision_repo / ".evo-specs").write_text("I am a regular file\n", encoding="utf-8")
        rc, _, err = self.run_eh("init", "blocked-by-file", "--title", "T", cwd=collision_repo)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR:", err)
        self.assertIn(".evo-specs", err)

    # Suggestion 3: `eh close --keep-local` reports `stage=closed` cleanly in `eh status`
    def test_suggestion3_keep_local_closed_status(self) -> None:
        cid = "keep-local-status"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "OK.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "OK",
                "--date",
                "2026-12-07",
            )[0],
            0,
        )
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")
        self.assertEqual(self.run_eh("close", cid, "--keep-local")[0], 0)

        # Local state still exists on disk
        self.assertTrue((self.repo / ".evo-specs" / ".local" / cid / "state.json").exists())

        # `eh status <id>` MUST report stage=closed, healthy=True, zero issues, and mention --keep-local
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["stage"], "closed")
        self.assertTrue(st["healthy"])
        self.assertEqual(st["issues"], [])
        self.assertTrue(st["local_kept"])
        self.assertTrue(any("--keep-local" in w for w in st["warnings"]))

        # `eh status` (no args) does not treat the closed change as active
        rc, out, err = self.run_eh("status", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["active_changes"], [])

    # Suggestion 4: GO.md and RULES.md conciseness and policy alignment
    def test_suggestion4_docs_concise_and_aligned(self) -> None:
        go_text = (REPO_ROOT / "GO.md").read_text(encoding="utf-8")
        rules_text = (REPO_ROOT / "RULES.md").read_text(encoding="utf-8")

        self.assertNotIn("planner_draft → generator → evaluator", go_text)
        self.assertNotIn("3 轮上限", rules_text)
        self.assertIn("轮次上限", rules_text)
        self.assertIn("任意活动阶段", rules_text)
        self.assertIn("eh approve", rules_text)
        self.assertIn("evidence/", rules_text)

    # Final polish 1: Multiline indented AC list items in spec.md align with evaluator.md
    def test_multiline_indented_ac_list_items_supported_in_spec_and_evaluator(self) -> None:
        cid = "multiline-ac"
        rc, _, err = self.run_eh("init", cid, "--title", "多行中文 AC 测试")
        self.assertEqual(rc, 0, err)
        spec_path = self.repo / ".evo-specs" / "changes" / cid / "spec.md"

        # Empty AC without indented continuation is still rejected
        spec_path.write_text(
            "# 多行中文 AC 测试\n\n"
            "- AC-01:\n"
            "  健康检查接口返回 200 且 JSON 包含 status=ok。\n"
            "- AC-02：\n"
            "- AC-03: 正常单行描述。\n",
            encoding="utf-8",
        )
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "同意", "--date", "2026-12-06")
        self.assertNotEqual(rc, 0)
        self.assertIn("AC-02", err)

        # Valid multiline Chinese AC list items with both ASCII ':' and full-width '：' succeed
        spec_path.write_text(
            "# 多行中文 AC 测试\n\n"
            "- AC-01:\n"
            "  健康检查接口返回 200 且 JSON 包含 status=ok。\n"
            "- AC-02：\n"
            "  - 未知路由返回 404，响应中不含内部堆栈。\n",
            encoding="utf-8",
        )
        rc, _, err = self.run_eh("approve", cid, "--human-quote", "同意按多行契约实施", "--date", "2026-12-06")
        self.assertEqual(rc, 0, err)
        state = json.loads((self.repo / ".evo-specs" / ".local" / cid / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["events"][-1]["ac_ids"], ["AC-01", "AC-02"])

        # Evaluator multiline indented Chinese conclusions also pass cleanly
        run_git(self.repo, "checkout", "-b", f"temp/{cid}")
        self.commit_change(self.repo, "ml.py", "ok = True\n", "feat: ml")
        self.write_local_note(self.repo, cid, "generator.md", "已完成实现。")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0)
        self.write_local_note(
            self.repo,
            cid,
            "evaluator.md",
            "- AC-01:\n"
            "  实测返回 200 且 status=ok，通过。\n"
            "- AC-02：\n"
            "  实测未知路径返回 404 且无堆栈，通过。\n",
        )
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")
        self.assertEqual(rc, 0, err)

    # Final polish 2: `eh close` cleanup order & invalid state.json change_id includes file path
    def test_close_cleanup_order_and_invalid_state_change_id_path(self) -> None:
        cid = "close-order"
        self.setup_ready_for_eval(cid)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "Verified.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "验收通过",
                "--date",
                "2026-12-07",
            )[0],
            0,
        )
        run_git(self.repo, "checkout", "main")
        run_git(self.repo, "merge", "--no-ff", f"temp/{cid}", "-m", f"Merge temp/{cid}")

        change_dir = (self.repo / ".evo-specs" / "changes" / cid).resolve()
        local_dir = (self.repo / ".evo-specs" / ".local" / cid).resolve()

        # Part A: If removing changes/<id>/ fails (e.g. Windows readonly/locked file),
        # branch must NOT be deleted yet, closed.tsv untouched, and .local/<id>/ preserved.
        real_rmtree = shutil.rmtree

        def fail_on_change_dir(path, *args, **kwargs):
            if Path(path).resolve() == change_dir:
                raise PermissionError("simulated file lock on Windows")
            return real_rmtree(path, *args, **kwargs)

        with mock.patch("eh.shutil.rmtree", side_effect=fail_on_change_dir):
            rc, _, err = self.run_eh("close", cid, "--delete-branch")
        self.assertEqual(rc, 1)
        self.assertIn("Failed to remove change directory", err)
        self.assertEqual(run_git(self.repo, "branch", "--list", f"temp/{cid}").stdout.strip(), f"temp/{cid}")
        self.assertFalse((self.repo / ".evo-specs" / "closed.tsv").exists())
        self.assertTrue((local_dir / "state.json").exists())

        # Retry succeeds with exact order: changes/<id>/ -> branch -d -> closed.tsv -> .local/<id>/
        order: list[str] = []
        real_run_git = eh.run_git
        real_append = eh.append_closed_ledger

        def spy_rmtree(path, *args, **kwargs):
            resolved = Path(path).resolve()
            if resolved == change_dir:
                order.append("remove_change_dir")
            elif resolved == local_dir:
                order.append("remove_local_dir")
            return real_rmtree(path, *args, **kwargs)

        def spy_run_git(args_list, *args, **kwargs):
            if args_list[:2] == ["branch", "-d"]:
                order.append("delete_branch")
            return real_run_git(args_list, *args, **kwargs)

        def spy_append(*args, **kwargs):
            order.append("append_closed_tsv")
            return real_append(*args, **kwargs)

        with (
            mock.patch("eh.shutil.rmtree", side_effect=spy_rmtree),
            mock.patch("eh.run_git", side_effect=spy_run_git),
            mock.patch("eh.append_closed_ledger", side_effect=spy_append),
        ):
            rc, _, err = self.run_eh("close", cid, "--delete-branch")
        self.assertEqual(rc, 0, err)
        self.assertEqual(
            order,
            ["remove_change_dir", "delete_branch", "append_closed_tsv", "remove_local_dir"],
        )
        self.assertFalse(change_dir.exists())
        self.assertFalse(local_dir.exists())
        self.assertEqual(run_git(self.repo, "branch", "--list", f"temp/{cid}").stdout.strip(), "")

        # Part B: Invalid change_id inside state.json reports EhError including state.json path
        cid_bad = "bad-state-cid"
        self.assertEqual(self.run_eh("init", cid_bad, "--title", "Bad State ID")[0], 0)
        state_path = self.repo / ".evo-specs" / ".local" / cid_bad / "state.json"
        st = json.loads(state_path.read_text(encoding="utf-8"))
        st["change_id"] = "../bad-id"
        state_path.write_text(json.dumps(st), encoding="utf-8")

        rc, _, err = self.run_eh("status", cid_bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR:", err)
        self.assertIn(str(state_path), err)
        self.assertIn("change_id", err)

    # Direct re-approval from active stages (generator/evaluator/acceptance) while rejecting ready_to_close
    def test_direct_reapprove_from_active_stages_and_reject_ready_to_close(self) -> None:
        cid = "direct-reapprove"
        self.setup_ready_for_eval(cid)
        state_path = self.repo / ".evo-specs" / ".local" / cid / "state.json"

        # 1. Fail cycle 1 -> generator cycle 2 with prior eval_verdict & implementation_commit
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: fail\n- AC-02: ok\n")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "FAIL_FIXABLE")
        self.assertEqual(rc, 0, err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["cycle"], 2)
        self.assertEqual(st["eval_verdict"], "FAIL_FIXABLE")
        self.assertIsNotNone(st["implementation_commit"])

        # Modify spec.md in `generator` stage -> status flags mismatch & hints `eh approve`
        self.write_valid_spec(self.repo, cid, title="Revised In Generator")
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        status_info = json.loads(out)
        self.assertFalse(status_info["spec_matches"])
        self.assertFalse(status_info["healthy"])
        self.assertTrue(any("eh approve" in item for item in status_info["issues"]))

        # Re-approve directly in `generator` stage -> revision=2, cycle=1, old conclusions cleared
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "generator阶段微调AC，重新批准",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["revision"], 2)
        self.assertEqual(st["cycle"], 1)
        self.assertIsNone(st["implementation_commit"])
        self.assertIsNone(st["eval_verdict"])
        self.assertIsNone(st["acceptance_status"])
        self.assertIsNone(st["acceptance_date"])

        # 2. Commit revised spec & code -> handoff to `evaluator` stage
        self.commit_change(self.repo, "v2.py", "x = 2\n", "feat: v2 after generator re-approve")
        self.write_local_note(self.repo, cid, "generator.md", "Updated for rev 2.")
        rc, _, err = self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")
        self.assertEqual(rc, 0, err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "evaluator")
        self.assertIsNotNone(st["implementation_commit"])

        # Modify spec.md in `evaluator` stage -> re-approve directly -> revision=3, cycle=1, cleared
        self.write_valid_spec(self.repo, cid, title="Revised In Evaluator")
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "evaluator阶段调整AC口径，重新批准",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["revision"], 3)
        self.assertEqual(st["cycle"], 1)
        self.assertIsNone(st["implementation_commit"])
        self.assertIsNone(st["eval_verdict"])
        self.assertIsNone(st["acceptance_status"])
        self.assertIsNone(st["acceptance_date"])

        # 3. Advance to `acceptance` stage -> re-approve directly -> revision=4, cycle=1, cleared
        self.commit_change(self.repo, "v3.py", "x = 3\n", "feat: v3 after evaluator re-approve")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0)
        self.write_local_note(self.repo, cid, "evaluator.md", "- AC-01: ok\n- AC-02: ok\n")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "acceptance")
        self.assertEqual(st["eval_verdict"], "PASS")

        self.write_valid_spec(self.repo, cid, title="Revised In Acceptance")
        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "acceptance阶段微调AC，重新批准",
            "--date",
            "2026-12-07",
        )
        self.assertEqual(rc, 0, err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "generator")
        self.assertEqual(st["revision"], 4)
        self.assertEqual(st["cycle"], 1)
        self.assertIsNone(st["implementation_commit"])
        self.assertIsNone(st["eval_verdict"])
        self.assertIsNone(st["acceptance_status"])
        self.assertIsNone(st["acceptance_date"])

        # 4. Advance to `ready_to_close` -> `eh approve` MUST still be rejected
        self.commit_change(self.repo, "v4.py", "x = 4\n", "feat: v4 final")
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "generator", "--status", "ready")[0], 0)
        self.assertEqual(self.run_eh("handoff", cid, "--stage", "evaluator", "--verdict", "PASS")[0], 0)
        self.write_local_note(self.repo, cid, "acceptance.md", "Verified rev 4.")
        self.assertEqual(
            self.run_eh(
                "accept",
                cid,
                "--decision",
                "ACCEPTED",
                "--human-quote",
                "验收通过",
                "--date",
                "2026-12-08",
            )[0],
            0,
        )
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "ready_to_close")

        rc, _, err = self.run_eh(
            "approve",
            cid,
            "--human-quote",
            "尝试在ready_to_close重批",
            "--date",
            "2026-12-08",
        )
        self.assertNotEqual(rc, 0)
        self.assertIn("ready_to_close", err)
        st = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(st["stage"], "ready_to_close")
        self.assertEqual(st["revision"], 4)

        # Modifying spec.md in ready_to_close flags issue without suggesting `eh approve`
        self.write_valid_spec(self.repo, cid, title="Modified After Acceptance")
        rc, out, err = self.run_eh("status", cid, "--json")
        self.assertEqual(rc, 0, err)
        status_info = json.loads(out)
        self.assertFalse(status_info["spec_matches"])
        self.assertFalse(status_info["healthy"])
        self.assertFalse(any("eh approve" in item for item in status_info["issues"]))


if __name__ == "__main__":
    unittest.main()
