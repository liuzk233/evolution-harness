#!/usr/bin/env python3
"""evolution-harness v2 single-file CLI (pure Python 3.10+ stdlib)."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2

STAGES = (
    "planner_draft",
    "generator",
    "evaluator",
    "acceptance",
    "ready_to_close",
    "blocked",
)

EVAL_VERDICTS = ("PASS", "FAIL_FIXABLE", "FAIL_PLAN", "BLOCKED")
ACCEPT_DECISIONS = ("ACCEPTED", "REJECTED_FIX", "REJECTED_PLAN")
GEN_STATUSES = ("ready", "blocked")
HUMAN_GATE_MODES = ("quote", "tty")

CLOSED_TSV_HEADER = "change_id\taccepted_date\tmerge_sha\tsummary"

CHANGE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
AC_ID_RE = re.compile(r"\bAC-\d+\b")
PLACEHOLDER_RE = re.compile(r"<TODO\b[^>]*>|<待填写[^>]*>|\{\{[^}]+\}\}")

# Structured Markdown entry patterns (applied after stripping HTML comments & fenced code blocks).
FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
HEADING_ANY_RE = re.compile(r"^\s*#{1,6}\s+")
SPEC_LIST_AC_RE = re.compile(
    r"^(\s*)(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(?:[*_`~]+\s*)?(AC-\d+)\b(?:\s*[*_`~]+)?(.*)$"
)
SPEC_HEADING_AC_RE = re.compile(
    r"^\s*#{1,6}\s+(?:[*_`~]+\s*)?(AC-\d+)\b(?:\s*[*_`~]+)?(.*)$"
)
SPEC_TABLE_AC_RE = re.compile(
    r"^\s*\|\s*(?:[*_`~]+\s*)?(AC-\d+)\b(?:\s*[*_`~]+)?\s*\|(.*)$"
)
EVAL_PLAIN_AC_RE = re.compile(
    r"^\s*(?:[*_`~]+\s*)?(AC-\d+)\b(?:\s*[*_`~]+)?(?:\s*[:：\-—–|]\s*|\s+)(.+)$"
)
BARE_AC_LINE_RE = re.compile(
    r"^\s*(?:[-*+]|\d+[.)]|#{1,6})?\s*(?:\[[ xX]\]\s+)?(?:[*_`~]+\s*)?(AC-\d+)\b(?:\s*[*_`~]+)?\s*[:：\-—–|]*\s*$"
)
NON_MEANINGFUL_CHARS_RE = re.compile(
    r"[\s`*_~#|>:\-—–.,;!?/\\()\[\]{}\"'：，。！？、|+]+"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "default_branch": "main",
    "branch_prefix": "temp/",
    "require_no_ff": True,
    "max_cycles": 3,
    "human_gate_mode": "quote",
}


class EhError(Exception):
    """Domain or validation error reported cleanly to CLI stderr."""


@dataclass(frozen=True)
class RepoContext:
    toplevel: Path
    main_root: Path
    config: dict[str, Any]
    main_root_is_git_dir: bool = False

    @property
    def evo_dir(self) -> Path:
        return self.toplevel / ".evo-specs"

    @property
    def changes_dir(self) -> Path:
        return self.evo_dir / "changes"

    @property
    def closed_tsv(self) -> Path:
        return self.evo_dir / "closed.tsv"

    @property
    def config_path(self) -> Path:
        return self.evo_dir / "config.json"

    @property
    def local_root(self) -> Path:
        return self.main_root / ".evo-specs" / ".local"

    def change_dir(self, change_id: str) -> Path:
        return self.changes_dir / change_id

    def spec_path(self, change_id: str) -> Path:
        return self.change_dir(change_id) / "spec.md"

    def local_dir(self, change_id: str) -> Path:
        return self.local_root / change_id

    def state_path(self, change_id: str) -> Path:
        return self.local_dir(change_id) / "state.json"

    def note_path(self, change_id: str, name: str) -> Path:
        return self.local_dir(change_id) / name

    def expected_branch(self, change_id: str) -> str:
        return f"{self.config['branch_prefix']}{change_id}"


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def utc_now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def ensure_directory(path: Path, label: str = "directory") -> None:
    """Create directory safely, raising EhError if a file occupies any path component."""
    try:
        if path.exists():
            if not path.is_dir():
                raise EhError(f"Expected {label} directory, but found non-directory: {path}")
            return
        path.mkdir(parents=True, exist_ok=True)
    except EhError:
        raise
    except OSError as exc:
        raise EhError(f"Cannot create {label} directory at {path}: {exc}") from exc


def ensure_not_file_occupied(path: Path, label: str) -> None:
    """Ensure path (if it exists) is a directory, not a regular file."""
    try:
        if path.exists() and not path.is_dir():
            raise EhError(f"Expected directory for {label}, but found file: {path}")
    except EhError:
        raise
    except OSError as exc:
        raise EhError(f"Filesystem error inspecting {label} at {path}: {exc}") from exc


def decode_utf8_bytes(raw: bytes, source_label: str) -> str:
    """Strictly decode UTF-8 bytes (rejecting UTF-16/invalid bytes) and strip one leading UTF-8 BOM."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise EhError(f"Invalid UTF-8 encoding in {source_label}: {exc}") from exc
    if text.startswith("\ufeff"):
        text = text[1:]
    return text


def read_utf8_text(path: Path, label: str = "file") -> str:
    """Read a UTF-8 file cleanly with path-annotated EhError on any I/O or encoding error."""
    try:
        if not path.exists():
            raise EhError(f"Required {label} not found: {path}")
        if not path.is_file():
            raise EhError(f"Expected file for {label}, but found non-file: {path}")
        raw = path.read_bytes()
    except EhError:
        raise
    except OSError as exc:
        raise EhError(f"Failed to read {label} at {path}: {exc}") from exc
    return decode_utf8_bytes(raw, f"{label} ({path})")


def write_text_atomic(path: Path, content: str, label: str = "file") -> None:
    """Write UTF-8 text atomically via temp file + os.replace."""
    ensure_directory(path.parent, f"parent of {label}")
    if path.exists() and not path.is_file():
        raise EhError(f"Cannot write {label}: non-file exists at {path}")
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except EhError:
        raise
    except OSError as exc:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise EhError(f"Failed to write {label} at {path}: {exc}") from exc


def run_git(
    args: list[str],
    cwd: Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise EhError(f"Failed to execute git ({' '.join(args)}): {exc}") from exc
    if check and proc.returncode != 0:
        msg = (proc.stderr or proc.stdout).strip() or f"git {' '.join(args)} failed"
        raise EhError(f"git command failed ({' '.join(args)}): {msg}")
    return proc


def run_git_bytes(
    args: list[str],
    cwd: Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    cmd = ["git", "-c", "core.quotepath=false", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
        )
    except OSError as exc:
        raise EhError(f"Failed to execute git ({' '.join(args)}): {exc}") from exc
    if check and proc.returncode != 0:
        err_bytes = proc.stderr or proc.stdout
        msg = err_bytes.decode("utf-8", errors="replace").strip() or f"git {' '.join(args)} failed"
        raise EhError(f"git command failed ({' '.join(args)}): {msg}")
    return proc


def list_worktrees(cwd: Path) -> list[dict[str, Any]]:
    """Parse `git worktree list --porcelain` (preferring -z) into structured worktree records."""
    proc_z = run_git_bytes(["worktree", "list", "--porcelain", "-z"], cwd=cwd, check=False)
    records: list[dict[str, Any]] = []
    if proc_z.returncode == 0 and proc_z.stdout:
        tokens = proc_z.stdout.decode("utf-8", errors="replace").split("\0")
        current: dict[str, Any] | None = None
        for token in tokens:
            if token == "":
                if current is not None:
                    records.append(current)
                    current = None
                continue
            if token.startswith("worktree "):
                if current is not None:
                    records.append(current)
                current = {
                    "path": Path(token[len("worktree ") :]).resolve(),
                    "head": None,
                    "branch": None,
                    "bare": False,
                    "detached": False,
                }
            elif current is not None:
                if token.startswith("HEAD "):
                    current["head"] = token[len("HEAD ") :]
                elif token.startswith("branch "):
                    current["branch"] = token[len("branch ") :]
                elif token == "bare":
                    current["bare"] = True
                elif token == "detached":
                    current["detached"] = True
        if current is not None:
            records.append(current)
        if records:
            return records

    proc = run_git(["worktree", "list", "--porcelain"], cwd=cwd, check=False)
    if proc.returncode != 0:
        raise EhError(
            f"Unable to list Git worktrees: {(proc.stderr or proc.stdout).strip()}"
        )
    current = None
    for line in proc.stdout.splitlines():
        if not line.strip():
            if current is not None:
                records.append(current)
                current = None
            continue
        if line.startswith("worktree "):
            if current is not None:
                records.append(current)
            current = {
                "path": Path(line[len("worktree ") :]).resolve(),
                "head": None,
                "branch": None,
                "bare": False,
                "detached": False,
            }
        elif current is not None:
            if line.startswith("HEAD "):
                current["head"] = line[len("HEAD ") :].strip()
            elif line.startswith("branch "):
                current["branch"] = line[len("branch ") :].strip()
            elif line.strip() == "bare":
                current["bare"] = True
            elif line.strip() == "detached":
                current["detached"] = True
    if current is not None:
        records.append(current)
    return records


def resolve_main_worktree_root(work_dir: Path) -> Path:
    """Resolve the unique main worktree root via the first `worktree <path>` in porcelain output."""
    worktrees = list_worktrees(work_dir)
    if not worktrees:
        raise EhError("Unable to determine main worktree root from 'git worktree list --porcelain'.")
    return worktrees[0]["path"]


def git_ref_exists(toplevel: Path, ref_name: str) -> bool:
    proc = run_git(["rev-parse", "--verify", "--quiet", ref_name], cwd=toplevel, check=False)
    return proc.returncode == 0


def read_git_blob_bytes(toplevel: Path, commit_ref: str, rel_path: str) -> bytes | None:
    """Read raw bytes of a regular-file blob at `<commit_ref>:<rel_path>` via `git cat-file -p`."""
    tree_proc = run_git(
        ["ls-tree", commit_ref, "--", rel_path],
        cwd=toplevel,
        check=False,
    )
    if tree_proc.returncode != 0 or not tree_proc.stdout.strip():
        return None
    line = tree_proc.stdout.splitlines()[0]
    meta = line.split("\t", 1)[0].split()
    if len(meta) < 3:
        return None
    mode, obj_type = meta[0], meta[1]
    if obj_type != "blob":
        raise EhError(f"Expected blob at '{commit_ref}:{rel_path}', found '{obj_type}'.")
    if mode not in ("100644", "100755"):
        raise EhError(
            f"Expected regular file blob at '{commit_ref}:{rel_path}', found mode '{mode}'."
        )
    blob_proc = run_git_bytes(
        ["cat-file", "-p", f"{commit_ref}:{rel_path}"],
        cwd=toplevel,
        check=False,
    )
    if blob_proc.returncode != 0:
        return None
    return blob_proc.stdout


def parse_config_text(text: str, source_label: str) -> dict[str, Any]:
    config = dict(DEFAULT_CONFIG)
    if not text.strip():
        raise EhError(f"Invalid config.json at {source_label}: file is empty.")
    try:
        raw = json.loads(text)
    except Exception as exc:
        raise EhError(f"Invalid config.json at {source_label}: {exc}") from exc
    if not isinstance(raw, dict):
        raise EhError(f"config.json must be a JSON object: {source_label}")

    unknown = set(raw.keys()) - set(DEFAULT_CONFIG.keys())
    if unknown:
        raise EhError(f"Unknown keys in config.json ({source_label}): {', '.join(sorted(unknown))}")

    config.update(raw)

    if not isinstance(config["default_branch"], str) or not config["default_branch"].strip():
        raise EhError(f"config.json ({source_label}): default_branch must be a non-empty string.")
    if not isinstance(config["branch_prefix"], str) or not config["branch_prefix"]:
        raise EhError(f"config.json ({source_label}): branch_prefix must be a non-empty string.")
    if not isinstance(config["require_no_ff"], bool):
        raise EhError(f"config.json ({source_label}): require_no_ff must be a boolean.")
    if (
        isinstance(config["max_cycles"], bool)
        or not isinstance(config["max_cycles"], int)
        or config["max_cycles"] < 1
    ):
        raise EhError(f"config.json ({source_label}): max_cycles must be an integer >= 1.")
    if config["human_gate_mode"] not in HUMAN_GATE_MODES:
        raise EhError(
            f"config.json ({source_label}): human_gate_mode must be one of "
            f"{', '.join(HUMAN_GATE_MODES)}."
        )
    return config


def load_config(config_path: Path) -> dict[str, Any]:
    ensure_not_file_occupied(config_path.parent, ".evo-specs")
    if not config_path.exists():
        return dict(DEFAULT_CONFIG)
    text = read_utf8_text(config_path, "config.json")
    return parse_config_text(text, str(config_path))


def load_config_from_ref(toplevel: Path, branch_name: str) -> dict[str, Any] | None:
    ref_name = f"refs/heads/{branch_name}"
    if not git_ref_exists(toplevel, ref_name):
        return None
    raw = read_git_blob_bytes(toplevel, ref_name, ".evo-specs/config.json")
    if raw is None:
        return dict(DEFAULT_CONFIG)
    text = decode_utf8_bytes(raw, f"{ref_name}:.evo-specs/config.json")
    return parse_config_text(text, f"{ref_name}:.evo-specs/config.json")


def _format_config_diff(
    current: dict[str, Any], other: dict[str, Any], other_label: str
) -> list[str]:
    diffs: list[str] = []
    for key in sorted(DEFAULT_CONFIG.keys()):
        if current.get(key) != other.get(key):
            diffs.append(f"{key}: current={current.get(key)!r} vs {other_label}={other.get(key)!r}")
    return diffs


def _is_strictly_tightening_default_config(cfg: dict[str, Any]) -> bool:
    """Return True iff cfg keeps structural keys identical to DEFAULT_CONFIG and only tightens gates."""
    if cfg["default_branch"] != DEFAULT_CONFIG["default_branch"]:
        return False
    if cfg["branch_prefix"] != DEFAULT_CONFIG["branch_prefix"]:
        return False
    if not cfg["require_no_ff"]:
        return False
    if cfg["max_cycles"] > DEFAULT_CONFIG["max_cycles"]:
        return False
    return True


def resolve_repo_context(cwd: Path | None = None) -> RepoContext:
    work_dir = (cwd or Path.cwd()).resolve()
    top_proc = run_git(["rev-parse", "--show-toplevel"], cwd=work_dir, check=False)
    if top_proc.returncode != 0:
        raise EhError("Not inside a Git working tree.")
    toplevel = Path(top_proc.stdout.strip()).resolve()

    common_proc = run_git(["rev-parse", "--git-common-dir"], cwd=work_dir, check=False)
    if common_proc.returncode != 0:
        raise EhError("Unable to locate Git common directory.")
    raw_common = Path(common_proc.stdout.strip())
    common_dir = (work_dir / raw_common).resolve() if not raw_common.is_absolute() else raw_common.resolve()

    main_root = resolve_main_worktree_root(work_dir)
    main_root_is_git_dir = main_root == common_dir

    ensure_not_file_occupied(toplevel / ".evo-specs", ".evo-specs")
    if not main_root_is_git_dir:
        ensure_not_file_occupied(main_root / ".evo-specs", "main worktree .evo-specs")

    current_cfg = load_config(toplevel / ".evo-specs" / "config.json")

    if not main_root_is_git_dir:
        main_wt_cfg = load_config(main_root / ".evo-specs" / "config.json")
        if toplevel != main_root:
            diffs_main = _format_config_diff(current_cfg, main_wt_cfg, "main_worktree")
            if diffs_main:
                raise EhError(
                    "Configuration mismatch between current worktree and main worktree "
                    f"({'; '.join(diffs_main)}). Sync .evo-specs/config.json with the main worktree "
                    "before proceeding."
                )
        default_branch = main_wt_cfg["default_branch"]
    else:
        default_branch = current_cfg["default_branch"]

    ref_name = f"refs/heads/{default_branch}"
    if git_ref_exists(toplevel, ref_name):
        raw_branch_cfg = read_git_blob_bytes(toplevel, ref_name, ".evo-specs/config.json")
        if raw_branch_cfg is not None:
            branch_cfg = parse_config_text(
                decode_utf8_bytes(raw_branch_cfg, f"{ref_name}:.evo-specs/config.json"),
                f"{ref_name}:.evo-specs/config.json",
            )
            diffs_branch = _format_config_diff(
                current_cfg, branch_cfg, f"default_branch({default_branch})"
            )
            if diffs_branch:
                raise EhError(
                    f"Configuration mismatch between current worktree and default_branch "
                    f"'{default_branch}' ({'; '.join(diffs_branch)}). Sync/commit "
                    f".evo-specs/config.json with '{default_branch}' before proceeding."
                )
        else:
            diffs_default = _format_config_diff(
                current_cfg, DEFAULT_CONFIG, f"default_branch({default_branch} defaults)"
            )
            if diffs_default:
                # Permit local-only tightening (e.g. enabling H1 tty mode on main worktree before commit),
                # while rejecting any weakening or linked-worktree divergence from default_branch defaults.
                in_primary = toplevel == main_root or main_root_is_git_dir
                if not (in_primary and _is_strictly_tightening_default_config(current_cfg)):
                    raise EhError(
                        f"Configuration mismatch between current worktree and default_branch "
                        f"'{default_branch}' ({'; '.join(diffs_default)}). Sync/commit "
                        f".evo-specs/config.json with '{default_branch}' before proceeding."
                    )
    elif default_branch != "main" and git_ref_exists(toplevel, "refs/heads/main"):
        # Guard against changing default_branch to a non-existent ref to bypass main's config.
        raw_main = read_git_blob_bytes(toplevel, "refs/heads/main", ".evo-specs/config.json")
        if raw_main is not None:
            main_ref_cfg = parse_config_text(
                decode_utf8_bytes(raw_main, "refs/heads/main:.evo-specs/config.json"),
                "refs/heads/main:.evo-specs/config.json",
            )
            diffs_fallback = _format_config_diff(current_cfg, main_ref_cfg, "refs/heads/main")
            if diffs_fallback:
                raise EhError(
                    "Configuration mismatch between current worktree and 'refs/heads/main' "
                    f"({'; '.join(diffs_fallback)}). Sync .evo-specs/config.json before proceeding."
                )

    return RepoContext(
        toplevel=toplevel,
        main_root=main_root,
        config=current_cfg,
        main_root_is_git_dir=main_root_is_git_dir,
    )


def validate_change_id(change_id: str) -> str:
    if (
        not isinstance(change_id, str)
        or not change_id
        or not CHANGE_ID_RE.match(change_id)
        or ".." in change_id
        or change_id.endswith(".")
        or change_id.endswith(".lock")
    ):
        raise EhError(
            f"Invalid change_id '{change_id}'. Use ASCII letters, digits, '.', '_', '-' "
            "(starting with letter/digit, no '..', no trailing '.' or '.lock')."
        )
    return change_id


def validate_iso_date(date_str: str | None) -> str:
    if not date_str or not isinstance(date_str, str) or not DATE_RE.match(date_str):
        raise EhError("Missing or invalid --date (expected strict YYYY-MM-DD).")
    try:
        datetime.date.fromisoformat(date_str)
    except ValueError as exc:
        raise EhError(f"Invalid calendar date '{date_str}': {exc}") from exc
    return date_str


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compute_spec_sha256_from_text(text: str) -> str:
    normalized = normalize_newlines(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_spec_sha256(spec_path: Path) -> str:
    text = read_utf8_text(spec_path, "spec.md")
    return compute_spec_sha256_from_text(text)


def strip_markdown_comments_and_fences(text: str) -> str:
    """Strip fenced code blocks (``` / ~~~) and HTML comments (<!-- ... -->) before AC parsing."""
    lines = normalize_newlines(text).splitlines()
    cleaned_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    in_comment = False

    for raw_line in lines:
        if in_fence:
            m_close = FENCE_CLOSE_RE.match(raw_line)
            if (
                m_close
                and m_close.group(1)[0] == fence_char
                and len(m_close.group(1)) >= fence_len
            ):
                in_fence = False
                fence_char = ""
                fence_len = 0
            cleaned_lines.append("")
            continue

        out_parts: list[str] = []
        idx = 0
        line_len = len(raw_line)
        while idx < line_len:
            if in_comment:
                end_idx = raw_line.find("-->", idx)
                if end_idx == -1:
                    idx = line_len
                    break
                in_comment = False
                idx = end_idx + 3
            else:
                start_idx = raw_line.find("<!--", idx)
                if start_idx == -1:
                    out_parts.append(raw_line[idx:])
                    break
                out_parts.append(raw_line[idx:start_idx])
                in_comment = True
                idx = start_idx + 4

        visible = "".join(out_parts)
        if not in_comment:
            m_open = FENCE_OPEN_RE.match(visible)
            if m_open:
                marker = m_open.group(1)
                rest = m_open.group(2)
                if not (marker[0] == "`" and "`" in rest):
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    cleaned_lines.append("")
                    continue

        cleaned_lines.append(visible)

    return "\n".join(cleaned_lines)


def _has_meaningful_text(text: str) -> bool:
    """Return True if text contains real descriptive content beyond AC IDs and punctuation."""
    without_ac = AC_ID_RE.sub("", text)
    stripped = NON_MEANINGFUL_CHARS_RE.sub("", without_ac)
    return bool(stripped)


def _is_ac_entry_start(line: str) -> bool:
    return bool(
        SPEC_LIST_AC_RE.match(line)
        or SPEC_HEADING_AC_RE.match(line)
        or SPEC_TABLE_AC_RE.match(line)
        or EVAL_PLAIN_AC_RE.match(line)
        or BARE_AC_LINE_RE.match(line)
    )


def _heading_has_body(lines: list[str], start_idx: int) -> bool:
    for j in range(start_idx + 1, len(lines)):
        nxt = lines[j]
        if not nxt.strip():
            continue
        if HEADING_ANY_RE.match(nxt) or _is_ac_entry_start(nxt):
            return False
        if _has_meaningful_text(nxt):
            return True
    return False


def _list_item_has_indented_body(lines: list[str], start_idx: int, base_indent: int) -> bool:
    for j in range(start_idx + 1, len(lines)):
        nxt = lines[j]
        if not nxt.strip():
            continue
        indent = len(nxt) - len(nxt.lstrip(" \t"))
        if indent <= base_indent:
            return False
        if _is_ac_entry_start(nxt):
            return False
        if _has_meaningful_text(nxt):
            return True
    return False


def parse_spec_ac_entries(spec_text: str) -> tuple[list[str], list[str]]:
    """Extract visible structured AC entries from spec.md.

    Returns (valid_ac_ids_ordered, empty_ac_ids_ordered).
    Only visible Markdown list items, headings, or table rows outside HTML comments and
    fenced code blocks count as AC entries, and each must carry a non-empty description.
    """
    visible = strip_markdown_comments_and_fences(spec_text)
    lines = visible.splitlines()
    valid_seen: set[str] = set()
    valid_ordered: list[str] = []
    empty_seen: set[str] = set()
    empty_ordered: list[str] = []

    for idx, line in enumerate(lines):
        m_list = SPEC_LIST_AC_RE.match(line)
        if m_list:
            base_indent = len(m_list.group(1))
            ac_id = m_list.group(2)
            rest = m_list.group(3)
            if _has_meaningful_text(rest) or _list_item_has_indented_body(lines, idx, base_indent):
                if ac_id not in valid_seen:
                    valid_seen.add(ac_id)
                    valid_ordered.append(ac_id)
            else:
                if ac_id not in empty_seen:
                    empty_seen.add(ac_id)
                    empty_ordered.append(ac_id)
            continue

        m_head = SPEC_HEADING_AC_RE.match(line)
        if m_head:
            ac_id = m_head.group(1)
            rest = m_head.group(2)
            if _has_meaningful_text(rest) or _heading_has_body(lines, idx):
                if ac_id not in valid_seen:
                    valid_seen.add(ac_id)
                    valid_ordered.append(ac_id)
            else:
                if ac_id not in empty_seen:
                    empty_seen.add(ac_id)
                    empty_ordered.append(ac_id)
            continue

        m_table = SPEC_TABLE_AC_RE.match(line)
        if m_table:
            ac_id = m_table.group(1)
            rest = m_table.group(2)
            if _has_meaningful_text(rest):
                if ac_id not in valid_seen:
                    valid_seen.add(ac_id)
                    valid_ordered.append(ac_id)
            else:
                if ac_id not in empty_seen:
                    empty_seen.add(ac_id)
                    empty_ordered.append(ac_id)
            continue

        m_bare = BARE_AC_LINE_RE.match(line)
        if m_bare:
            ac_id = m_bare.group(1)
            if ac_id not in empty_seen:
                empty_seen.add(ac_id)
                empty_ordered.append(ac_id)

    return valid_ordered, empty_ordered


def extract_ac_ids(spec_text: str) -> list[str]:
    """Return ordered valid visible AC IDs from spec.md."""
    valid_ids, _ = parse_spec_ac_entries(spec_text)
    return valid_ids


def parse_evaluator_ac_coverage(eval_text: str) -> set[str]:
    """Return set of AC IDs that have a visible entry with non-empty conclusion in evaluator.md."""
    visible = strip_markdown_comments_and_fences(eval_text)
    lines = visible.splitlines()
    covered: set[str] = set()

    for idx, line in enumerate(lines):
        matches = list(AC_ID_RE.finditer(line))
        if not matches:
            continue

        m_list = SPEC_LIST_AC_RE.match(line)
        if m_list and len(matches) == 1:
            base_indent = len(m_list.group(1))
            ac_id = m_list.group(2)
            rest = m_list.group(3)
            if _has_meaningful_text(rest) or _list_item_has_indented_body(lines, idx, base_indent):
                covered.add(ac_id)
            continue

        m_head = SPEC_HEADING_AC_RE.match(line)
        if m_head and len(matches) == 1:
            ac_id = m_head.group(1)
            rest = m_head.group(2)
            if _has_meaningful_text(rest) or _heading_has_body(lines, idx):
                covered.add(ac_id)
            continue

        m_table = SPEC_TABLE_AC_RE.match(line)
        if m_table and len(matches) == 1:
            ac_id = m_table.group(1)
            rest = m_table.group(2)
            if _has_meaningful_text(rest):
                covered.add(ac_id)
            continue

        # General visible line (supports single-AC lines like `AC-01: ok` as well as
        # multi-AC lines like `AC-01 ok; AC-02 ok`, while rejecting bare `AC-01`, `AC-01, AC-02`,
        # `AC-01:`, or ACs hidden in comments/code fences).
        for i, m in enumerate(matches):
            ac_id = m.group(0)
            seg_end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            segment = line[m.end() : seg_end]
            if _has_meaningful_text(segment):
                covered.add(ac_id)

    return covered


def extract_title_from_spec(spec_text: str, fallback: str) -> str:
    for line in normalize_newlines(spec_text).splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            title = stripped[2:].strip()
            if title:
                return title
    return fallback


def validate_spec_for_approval(spec_path: Path) -> tuple[str, list[str]]:
    text = normalize_newlines(read_utf8_text(spec_path, "spec.md"))
    if not text.lstrip("\ufeff").strip():
        raise EhError("spec.md is empty.")

    placeholders = PLACEHOLDER_RE.findall(text)
    if placeholders:
        sample = ", ".join(sorted(set(placeholders))[:3])
        raise EhError(f"spec.md still contains unreplaced placeholder(s): {sample}")

    ac_ids, empty_ac_ids = parse_spec_ac_entries(text)
    if empty_ac_ids:
        raise EhError(
            f"spec.md has empty AC description for {', '.join(empty_ac_ids)}."
        )
    if not ac_ids:
        raise EhError(
            "spec.md must contain at least one visible numbered AC entry "
            "(e.g. '- AC-01: ...' or '### AC-01: ...') outside comments and code blocks."
        )

    sha = compute_spec_sha256_from_text(text)
    return sha, ac_ids


def parse_closed_ledger_text(text: str, source_label: str) -> list[dict[str, str]]:
    normalized = normalize_newlines(text)
    lines = [ln for ln in normalized.splitlines() if ln.strip()]
    if not lines:
        return []
    start_idx = 1 if lines[0] == CLOSED_TSV_HEADER else 0
    rows: list[dict[str, str]] = []
    for idx, line in enumerate(lines[start_idx:], start=start_idx + 1):
        parts = line.split("\t")
        if len(parts) != 4:
            raise EhError(
                f"Malformed closed.tsv ({source_label}) at line {idx}: "
                "expected 4 tab-separated fields."
            )
        cid, acc_date, merge_sha, summary = parts
        validate_change_id(cid)
        validate_iso_date(acc_date)
        if not SHA40_RE.match(merge_sha):
            raise EhError(
                f"Malformed closed.tsv ({source_label}) at line {idx}: "
                f"invalid merge_sha '{merge_sha}'."
            )
        rows.append(
            {
                "change_id": cid,
                "accepted_date": acc_date,
                "merge_sha": merge_sha,
                "summary": summary,
            }
        )
    return rows


def read_closed_ledger(closed_tsv: Path) -> list[dict[str, str]]:
    ensure_not_file_occupied(closed_tsv.parent, ".evo-specs")
    if not closed_tsv.exists():
        return []
    text = read_utf8_text(closed_tsv, "closed.tsv")
    return parse_closed_ledger_text(text, str(closed_tsv))


def load_authoritative_closed_ledger(ctx: RepoContext) -> dict[str, dict[str, str]]:
    """Merge closed.tsv from default_branch tip, main worktree, and current worktree."""
    sources: list[tuple[str, list[dict[str, str]]]] = []

    default_branch = ctx.config["default_branch"]
    ref_name = f"refs/heads/{default_branch}"
    if git_ref_exists(ctx.toplevel, ref_name):
        raw = read_git_blob_bytes(ctx.toplevel, ref_name, ".evo-specs/closed.tsv")
        if raw is not None:
            text = decode_utf8_bytes(raw, f"{ref_name}:.evo-specs/closed.tsv")
            sources.append((f"{ref_name}:.evo-specs/closed.tsv", parse_closed_ledger_text(text, f"{ref_name}:.evo-specs/closed.tsv")))

    if not ctx.main_root_is_git_dir:
        main_closed = ctx.main_root / ".evo-specs" / "closed.tsv"
        if main_closed.exists():
            sources.append((str(main_closed), read_closed_ledger(main_closed)))

    if (ctx.main_root_is_git_dir or ctx.toplevel != ctx.main_root) and ctx.closed_tsv.exists():
        sources.append((str(ctx.closed_tsv), read_closed_ledger(ctx.closed_tsv)))

    merged: dict[str, dict[str, str]] = {}
    for _src, rows in sources:
        for row in rows:
            cid = row["change_id"]
            existing = merged.get(cid)
            if existing is not None:
                if (
                    existing["merge_sha"] != row["merge_sha"]
                    or existing["accepted_date"] != row["accepted_date"]
                ):
                    raise EhError(
                        f"Conflicting closed.tsv entries for '{cid}' across repo sources "
                        f"({existing['merge_sha']} vs {row['merge_sha']})."
                    )
            else:
                merged[cid] = row
    return merged


def find_authoritative_closed_entry(ctx: RepoContext, change_id: str) -> dict[str, str] | None:
    return load_authoritative_closed_ledger(ctx).get(change_id)


def find_closed_entry(closed_tsv: Path, change_id: str) -> dict[str, str] | None:
    for row in read_closed_ledger(closed_tsv):
        if row["change_id"] == change_id:
            return row
    return None


def append_closed_ledger(
    closed_tsv: Path,
    change_id: str,
    accepted_date: str,
    merge_sha: str,
    summary: str,
) -> None:
    clean_summary = " ".join(summary.replace("\t", " ").splitlines()).strip() or change_id
    ensure_directory(closed_tsv.parent, ".evo-specs")
    row_line = f"{change_id}\t{accepted_date}\t{merge_sha}\t{clean_summary}\n"
    if not closed_tsv.exists():
        write_text_atomic(closed_tsv, f"{CLOSED_TSV_HEADER}\n{row_line}", "closed.tsv")
        return
    existing = normalize_newlines(read_utf8_text(closed_tsv, "closed.tsv"))
    if not existing.strip():
        write_text_atomic(closed_tsv, f"{CLOSED_TSV_HEADER}\n{row_line}", "closed.tsv")
        return
    if not existing.endswith("\n"):
        existing += "\n"
    write_text_atomic(closed_tsv, existing + row_line, "closed.tsv")


def _is_non_bool_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_state_schema(
    data: Any, state_path: Path, expected_change_id: str | None = None
) -> dict[str, Any]:
    """Validate full state.json schema & types; convert any corruption into EhError."""
    if not isinstance(data, dict):
        raise EhError(f"Invalid state.json at {state_path}: root must be a JSON object.")

    sv = data.get("schema_version")
    if not _is_non_bool_int(sv) or sv != SCHEMA_VERSION:
        raise EhError(
            f"Unsupported or invalid state.json schema_version at {state_path} "
            f"(expected {SCHEMA_VERSION})."
        )

    cid = data.get("change_id")
    if not isinstance(cid, str) or not cid:
        raise EhError(f"Invalid state.json at {state_path}: 'change_id' must be a non-empty string.")
    try:
        validate_change_id(cid)
    except EhError as exc:
        raise EhError(f"Invalid state.json at {state_path}: invalid 'change_id': {exc}") from exc
    if expected_change_id is not None and cid != expected_change_id:
        raise EhError(
            f"Invalid state.json at {state_path}: 'change_id' is '{cid}', expected '{expected_change_id}'."
        )

    title = data.get("title")
    if not isinstance(title, str):
        raise EhError(f"Invalid state.json at {state_path}: 'title' must be a string.")

    stage = data.get("stage")
    if not isinstance(stage, str) or stage not in STAGES:
        raise EhError(
            f"Invalid state.json at {state_path}: 'stage' must be one of {', '.join(STAGES)}."
        )

    revision = data.get("revision")
    if not _is_non_bool_int(revision) or revision < 0:
        raise EhError(f"Invalid state.json at {state_path}: 'revision' must be an integer >= 0.")

    cycle = data.get("cycle")
    if not _is_non_bool_int(cycle) or cycle < 0:
        raise EhError(f"Invalid state.json at {state_path}: 'cycle' must be an integer >= 0.")

    planner_sha = data.get("planner_sha256")
    if planner_sha is not None and (not isinstance(planner_sha, str) or not SHA256_RE.match(planner_sha)):
        raise EhError(
            f"Invalid state.json at {state_path}: 'planner_sha256' must be null or 64-char hex SHA-256."
        )

    impl_commit = data.get("implementation_commit")
    if impl_commit is not None and (not isinstance(impl_commit, str) or not SHA40_RE.match(impl_commit)):
        raise EhError(
            f"Invalid state.json at {state_path}: 'implementation_commit' must be null or 40-char hex SHA."
        )

    eval_verdict = data.get("eval_verdict")
    if eval_verdict is not None and (
        not isinstance(eval_verdict, str) or eval_verdict not in EVAL_VERDICTS
    ):
        raise EhError(
            f"Invalid state.json at {state_path}: 'eval_verdict' must be null or one of {', '.join(EVAL_VERDICTS)}."
        )

    acc_status = data.get("acceptance_status")
    if acc_status is not None and (
        not isinstance(acc_status, str) or acc_status not in ACCEPT_DECISIONS
    ):
        raise EhError(
            f"Invalid state.json at {state_path}: 'acceptance_status' must be null or one of {', '.join(ACCEPT_DECISIONS)}."
        )

    acc_date = data.get("acceptance_date")
    if acc_date is not None:
        if not isinstance(acc_date, str):
            raise EhError(
                f"Invalid state.json at {state_path}: 'acceptance_date' must be null or YYYY-MM-DD string."
            )
        try:
            validate_iso_date(acc_date)
        except EhError as exc:
            raise EhError(f"Invalid state.json at {state_path}: invalid 'acceptance_date': {exc}") from exc

    events = data.get("events")
    if not isinstance(events, list):
        raise EhError(f"Invalid state.json at {state_path}: 'events' must be a list.")

    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            raise EhError(f"Invalid state.json at {state_path}: events[{i}] must be a JSON object.")
        etype = ev.get("type")
        if not isinstance(etype, str) or not etype.strip():
            raise EhError(
                f"Invalid state.json at {state_path}: events[{i}].type must be a non-empty string."
            )
        for int_field in ("revision", "cycle", "next_cycle"):
            if int_field in ev and ev[int_field] is not None and not _is_non_bool_int(ev[int_field]):
                raise EhError(
                    f"Invalid state.json at {state_path}: events[{i}].{int_field} must be an integer."
                )
        for str_field in (
            "timestamp",
            "decision",
            "verdict",
            "date",
            "human_quote",
            "source",
            "status",
            "branch",
            "next_stage",
            "implementation_commit",
            "planner_sha256",
        ):
            if str_field in ev and ev[str_field] is not None and not isinstance(ev[str_field], str):
                raise EhError(
                    f"Invalid state.json at {state_path}: events[{i}].{str_field} must be a string or null."
                )

    return data


def read_state(state_path: Path, expected_change_id: str | None = None) -> dict[str, Any]:
    ensure_not_file_occupied(state_path.parent.parent, ".evo-specs/.local")
    ensure_not_file_occupied(state_path.parent, "local change directory")
    if not state_path.exists():
        raise EhError(f"Local state not found: {state_path}")
    text = read_utf8_text(state_path, "state.json")
    try:
        data = json.loads(text)
    except Exception as exc:
        raise EhError(f"Corrupted state.json at {state_path}: {exc}") from exc
    return validate_state_schema(data, state_path, expected_change_id=expected_change_id)


def write_state(state_path: Path, state: dict[str, Any]) -> None:
    validate_state_schema(state, state_path)
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    write_text_atomic(state_path, payload, "state.json")


def get_current_branch(toplevel: Path) -> str | None:
    proc = run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], cwd=toplevel, check=False)
    if proc.returncode != 0:
        return None
    branch = proc.stdout.strip()
    return branch or None


def get_head_sha(toplevel: Path) -> str | None:
    proc = run_git(["rev-parse", "--verify", "HEAD"], cwd=toplevel, check=False)
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha if SHA40_RE.match(sha) else None


def get_dirty_entries(toplevel: Path) -> list[str]:
    proc = run_git(["status", "--porcelain", "--untracked-files=all"], cwd=toplevel)
    dirty: list[str] = []
    for line in proc.stdout.splitlines():
        if not line:
            continue
        status_code = line[:2]
        path_part = line[3:].strip().strip('"').replace("\\", "/")
        # Ignore untracked runtime local layer if target repo hasn't gitignored it yet,
        # while still catching staged/modified files under .evo-specs/.local/.
        if status_code == "??" and (
            path_part == ".evo-specs/.local" or path_part.startswith(".evo-specs/.local/")
        ):
            continue
        dirty.append(line)
    return dirty


def is_ancestor(toplevel: Path, ancestor_sha: str, descendant_ref: str = "HEAD") -> bool:
    proc = run_git(
        ["merge-base", "--is-ancestor", ancestor_sha, descendant_ref],
        cwd=toplevel,
        check=False,
    )
    return proc.returncode == 0


def get_commit_parents(toplevel: Path, commit_sha: str) -> list[str]:
    proc = run_git(["rev-list", "--parents", "-n", "1", commit_sha], cwd=toplevel)
    parts = proc.stdout.strip().split()
    return parts[1:] if len(parts) > 1 else []


def get_commit_tree(toplevel: Path, commit_sha: str) -> str:
    proc = run_git(["rev-parse", f"{commit_sha}^{{tree}}"], cwd=toplevel)
    return proc.stdout.strip()


def _spec_blob_matches_in_commit(
    toplevel: Path, commit_ref: str, change_id: str, expected_sha: str
) -> tuple[bool, str | None]:
    rel_spec = f".evo-specs/changes/{change_id}/spec.md"
    raw = read_git_blob_bytes(toplevel, commit_ref, rel_spec)
    if raw is None:
        return False, f"'{rel_spec}' is missing from Git commit '{commit_ref}'."
    try:
        text = decode_utf8_bytes(raw, f"{commit_ref}:{rel_spec}")
    except EhError as exc:
        return False, str(exc)
    blob_sha = compute_spec_sha256_from_text(text)
    if blob_sha != expected_sha:
        return (
            False,
            f"'{rel_spec}' in Git commit '{commit_ref}' does not match approved planner_sha256.",
        )
    return True, None


def verify_spec_in_commit(
    ctx: RepoContext, change_id: str, commit_ref: str, expected_sha: str, label: str
) -> None:
    ok, reason = _spec_blob_matches_in_commit(ctx.toplevel, commit_ref, change_id, expected_sha)
    if not ok:
        raise EhError(
            f"Committed spec.md verification failed for {label} ({commit_ref}): {reason} "
            "Ensure the approved spec.md is committed cleanly in Git."
        )


def find_no_ff_merge_commit(
    toplevel: Path,
    default_branch: str,
    impl_commit: str,
    change_id: str,
    expected_spec_sha: str | None = None,
) -> tuple[str | None, str | None]:
    """Find a genuine first-parent two-parent merge commit M on default_branch for impl_commit.

    Enforces:
    1. M is on `git rev-list --first-parent --merges refs/heads/<default_branch>`.
    2. M has exactly 2 parents and M^2 == impl_commit (rejects side-branch integration merges).
    3. impl_commit is NOT an ancestor of M^1.
    4. M is not an empty/`-s ours` merge: if M^2 differs in tree from merge-base(M^1, M^2),
       M^{tree} must differ from M^1^{tree}.
    5. When expected_spec_sha is given, M contains `.evo-specs/changes/<id>/spec.md` with
       normalized sha256 == expected_spec_sha.
    """
    ref_target = f"refs/heads/{default_branch}"
    if not git_ref_exists(toplevel, ref_target):
        ref_target = "HEAD"

    proc = run_git(
        ["rev-list", "--first-parent", "--merges", ref_target],
        cwd=toplevel,
        check=False,
    )
    if proc.returncode != 0:
        return None, f"Failed to inspect first-parent merge history of '{default_branch}'."

    candidates = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    rejection_reason: str | None = None

    for commit in candidates:
        parents = get_commit_parents(toplevel, commit)
        if len(parents) != 2:
            continue
        p1, p2 = parents[0], parents[1]
        if p2 != impl_commit:
            continue

        if is_ancestor(toplevel, impl_commit, p1):
            rejection_reason = (
                f"Merge commit '{commit}' rejected: implementation_commit '{impl_commit}' "
                "is already an ancestor of its first parent."
            )
            continue

        m_tree = get_commit_tree(toplevel, commit)
        p1_tree = get_commit_tree(toplevel, p1)
        p2_tree = get_commit_tree(toplevel, p2)

        mb_proc = run_git(["merge-base", p1, p2], cwd=toplevel, check=False)
        branch_has_tree_diff = True
        if mb_proc.returncode == 0 and mb_proc.stdout.strip():
            mb_tree = get_commit_tree(toplevel, mb_proc.stdout.strip())
            branch_has_tree_diff = p2_tree != mb_tree

        if branch_has_tree_diff and m_tree == p1_tree:
            rejection_reason = (
                f"Merge commit '{commit}' rejected: appears to be an empty or '-s ours' merge "
                "(merge tree equals first-parent tree despite branch changes)."
            )
            continue

        if expected_spec_sha is not None:
            ok, reason = _spec_blob_matches_in_commit(
                toplevel, commit, change_id, expected_spec_sha
            )
            if not ok:
                rejection_reason = f"Merge commit '{commit}' rejected: {reason}"
                continue

        return commit, None

    return None, rejection_reason


def verify_human_gate(
    ctx: RepoContext,
    action_label: str,
    change_id: str,
    human_quote: str | None,
    date_str: str | None,
) -> tuple[str, str, str]:
    quote = (human_quote or "").strip()
    if not quote:
        raise EhError(
            f"Human gate requires explicit non-empty --human-quote for '{action_label}'."
        )
    valid_date = validate_iso_date(date_str)
    is_tty = bool(sys.stdin.isatty())
    source = "tty" if is_tty else "non_tty"
    mode = ctx.config["human_gate_mode"]

    if mode == "tty":
        if not is_tty:
            raise EhError(
                f"human_gate_mode is 'tty' (H1): non-interactive terminal cannot execute "
                f"'{action_label}'. Run manually in an interactive terminal to confirm."
            )
        prompt = (
            f"[H1 TTY Gate] Confirm {action_label} for '{change_id}' "
            f"(date={valid_date}, quote={quote!r})? Type 'yes' to proceed: "
        )
        try:
            answer = input(prompt).strip().lower()
        except EOFError as exc:
            raise EhError("Interactive confirmation aborted (EOF).") from exc
        if answer not in ("yes", "y"):
            raise EhError("Interactive confirmation rejected by user.")

    return quote, valid_date, source


def is_human_authorized_cycle(state: dict[str, Any]) -> bool:
    """Return True iff the current (revision, cycle) was explicitly unlocked by human REJECTED_FIX.

    An evaluator verdict of BLOCKED pauses the same authorized cycle for external unblocking
    without consuming the human override; substantive verdicts (PASS/FAIL_FIXABLE/FAIL_PLAN)
    consume it.
    """
    revision = state.get("revision")
    cycle = state.get("cycle")
    events = state.get("events") or []
    for event in reversed(events):
        etype = event.get("type")
        if etype == "approve":
            return False
        if etype == "handoff_evaluator":
            if event.get("revision") == revision and event.get("cycle") == cycle:
                if event.get("verdict") == "BLOCKED":
                    continue
                return False
        if etype == "accept":
            if (
                event.get("decision") == "REJECTED_FIX"
                and event.get("revision") == revision
                and event.get("next_cycle") == cycle
            ):
                return True
            return False
    return False


def _can_resume_from_blocked(state: dict[str, Any], max_cycles: int) -> bool:
    cycle = int(state.get("cycle", 0))
    if state.get("eval_verdict") == "FAIL_FIXABLE" and cycle >= max_cycles:
        return False
    if cycle < 1:
        return False
    if cycle > max_cycles and not is_human_authorized_cycle(state):
        return False
    return True


def get_latest_human_gate(state: dict[str, Any]) -> dict[str, Any] | None:
    for event in reversed(state.get("events") or []):
        if event.get("type") in ("approve", "accept"):
            return {
                "type": event.get("type"),
                "decision": event.get("decision"),
                "date": event.get("date"),
                "source": event.get("source"),
                "human_quote": event.get("human_quote"),
                "revision": event.get("revision"),
                "cycle": event.get("cycle"),
            }
    return None


def require_non_empty_note(note_path: Path, label: str) -> str:
    if not note_path.exists():
        raise EhError(f"Required local note missing: {note_path} ({label})")
    text = read_utf8_text(note_path, f"{label} note")
    if not text.lstrip("\ufeff").strip():
        raise EhError(f"Required local note is empty: {note_path} ({label})")
    return text


def list_active_change_ids(ctx: RepoContext) -> list[str]:
    closed_ids = set(load_authoritative_closed_ledger(ctx).keys())
    ids: set[str] = set()

    ensure_not_file_occupied(ctx.evo_dir, ".evo-specs")
    ensure_not_file_occupied(ctx.changes_dir, ".evo-specs/changes")
    ensure_not_file_occupied(ctx.local_root, ".evo-specs/.local")

    if ctx.changes_dir.exists():
        try:
            for item in ctx.changes_dir.iterdir():
                if item.is_dir() and (item / "spec.md").exists():
                    ids.add(item.name)
        except OSError as exc:
            raise EhError(f"Failed to scan {ctx.changes_dir}: {exc}") from exc
    if ctx.local_root.exists():
        try:
            for item in ctx.local_root.iterdir():
                if item.is_dir() and (item / "state.json").exists():
                    ids.add(item.name)
        except OSError as exc:
            raise EhError(f"Failed to scan {ctx.local_root}: {exc}") from exc
    return sorted(ids - closed_ids)


def build_spec_skeleton(change_id: str, title: str) -> str:
    return (
        f"# {title}\n\n"
        f"<!-- change_id: {change_id} -->\n\n"
        "## 目标与背景\n\n"
        "<TODO: 描述人类真实意图、背景、边界与非目标>\n\n"
        "## 验收标准（AC）\n\n"
        "- AC-01: <TODO: 描述可观察、可验证的验收标准>\n\n"
        "## 实施计划与约束\n\n"
        "<TODO: 描述关键实现路径、影响面、风险与回退/数据保护约束>\n\n"
        "## 审批摘要\n\n"
        "<!-- 获批后本文件只读；人工批准原文与日期由 eh approve 记录于 state.json -->\n"
    )


def inspect_change_status(ctx: RepoContext, change_id: str) -> dict[str, Any]:
    ensure_not_file_occupied(ctx.changes_dir, ".evo-specs/changes")
    ensure_not_file_occupied(ctx.change_dir(change_id), f"change directory ({change_id})")
    ensure_not_file_occupied(ctx.local_root, ".evo-specs/.local")
    ensure_not_file_occupied(ctx.local_dir(change_id), f"local change directory ({change_id})")

    spec_path = ctx.spec_path(change_id)
    state_path = ctx.state_path(change_id)

    # Authoritative closed ledger always takes priority over leftover --keep-local state or stale worktree spec.md.
    closed = find_authoritative_closed_entry(ctx, change_id)
    if closed is not None:
        warnings: list[str] = []
        local_kept = ctx.local_dir(change_id).exists()
        if local_kept:
            warnings.append(
                f"Local notes/state preserved at {ctx.local_dir(change_id)} (kept via --keep-local)."
            )
        if spec_path.exists():
            warnings.append(
                f"Stale spec.md still present in current worktree ({spec_path}); "
                f"sync with '{ctx.config['default_branch']}'."
            )
        return {
            "change_id": change_id,
            "stage": "closed",
            "healthy": True,
            "issues": [],
            "warnings": warnings,
            "local_kept": local_kept,
            "latest_human_gate": None,
            "closed": closed,
            "next_action": f"Change '{change_id}' is closed. Use 'eh show {change_id}' to view its approved spec.",
        }

    spec_exists = spec_path.exists()
    state_exists = state_path.exists()

    branch = get_current_branch(ctx.toplevel)
    head = get_head_sha(ctx.toplevel)
    dirty = get_dirty_entries(ctx.toplevel)
    expected_branch = ctx.expected_branch(change_id)

    if not spec_exists and not state_exists:
        raise EhError(f"Change '{change_id}' not found in active changes or closed.tsv.")

    if spec_exists and not state_exists:
        return {
            "change_id": change_id,
            "stage": "unadopted",
            "healthy": False,
            "issues": [f"Missing local state file: {state_path}"],
            "warnings": [],
            "branch": branch,
            "expected_branch": expected_branch,
            "head": head,
            "working_tree_clean": len(dirty) == 0,
            "latest_human_gate": None,
            "next_action": f"Run 'eh adopt {change_id}' to reconstruct local state from spec.md.",
        }

    state = read_state(state_path, expected_change_id=change_id)
    stage = state["stage"]
    max_cycles = ctx.config["max_cycles"]
    default_branch = ctx.config["default_branch"]

    issues: list[str] = []
    warnings = []

    live_spec_sha: str | None = None
    if not spec_exists:
        issues.append(f"spec.md missing in current worktree: {spec_path}")
    else:
        live_spec_sha = compute_spec_sha256(spec_path)

    recorded_sha = state.get("planner_sha256")
    spec_matches: bool | None = None
    if recorded_sha is not None and live_spec_sha is not None:
        spec_matches = live_spec_sha == recorded_sha
        if not spec_matches:
            if stage in ("generator", "evaluator", "acceptance"):
                issues.append(
                    "spec.md fingerprint mismatch (contract modified without re-approval; "
                    f"restore spec.md or re-approve via 'eh approve {change_id} ...')."
                )
            elif stage == "ready_to_close":
                issues.append(
                    "spec.md fingerprint mismatch (contract modified after acceptance; restore spec.md)."
                )
            elif stage == "blocked":
                warnings.append(
                    "spec.md modified since last approval; re-approval via 'eh approve' is required before resuming."
                )

    # Branch check
    if stage in ("evaluator", "acceptance"):
        if branch != expected_branch:
            issues.append(
                f"Branch mismatch: on '{branch or 'DETACHED'}', expected '{expected_branch}'."
            )
    elif stage == "generator":
        if branch != expected_branch:
            warnings.append(
                f"Currently on '{branch or 'DETACHED'}'; switch to '{expected_branch}' before handing off."
            )
    elif stage == "ready_to_close":
        if branch != default_branch:
            warnings.append(
                f"Currently on '{branch or 'DETACHED'}'; switch to '{default_branch}' after merging to run 'eh close'."
            )

    # Working tree cleanliness
    if dirty:
        if stage in ("evaluator", "acceptance"):
            issues.append(f"Working tree is dirty ({len(dirty)} item(s)).")
        else:
            warnings.append(f"Working tree has uncommitted changes ({len(dirty)} item(s)).")

    # HEAD == implementation_commit & committed spec.md blob check
    impl_commit = state.get("implementation_commit")
    head_matches: bool | None = None
    if stage in ("evaluator", "acceptance"):
        if not impl_commit:
            issues.append("implementation_commit is not recorded.")
        else:
            head_matches = head == impl_commit
            if not head_matches:
                issues.append(
                    f"HEAD drift detected: HEAD is '{head or 'NONE'}', expected implementation_commit '{impl_commit}'."
                )
            elif recorded_sha is not None:
                ok_blob, blob_err = _spec_blob_matches_in_commit(
                    ctx.toplevel, impl_commit, change_id, recorded_sha
                )
                if not ok_blob:
                    issues.append(f"Committed spec.md invalid in implementation_commit: {blob_err}")

    # Cycle limit check
    cycle = state.get("cycle", 0)
    human_authorized = is_human_authorized_cycle(state)
    if stage == "generator" and cycle > max_cycles and not human_authorized:
        issues.append(
            f"Cycle {cycle} exceeds max_cycles ({max_cycles}) without human REJECTED_FIX authorization."
        )

    # Compute single next action route
    if issues:
        next_action = f"Resolve {len(issues)} blocking issue(s) above before advancing '{change_id}'."
    elif stage == "planner_draft":
        next_action = (
            f"Finalize {spec_path.name} and obtain human approval: "
            f"eh approve {change_id} --human-quote \"...\" --date YYYY-MM-DD"
        )
    elif stage == "generator":
        next_action = (
            f"Implement on '{expected_branch}', write .local/{change_id}/generator.md, commit cleanly, "
            f"then run: eh handoff {change_id} --stage generator --status ready"
        )
    elif stage == "evaluator":
        next_action = (
            f"Independently verify all ACs, write .local/{change_id}/evaluator.md, "
            f"then run: eh handoff {change_id} --stage evaluator --verdict <PASS|FAIL_FIXABLE|FAIL_PLAN|BLOCKED>"
        )
    elif stage == "acceptance":
        next_action = (
            f"Perform human acceptance, write .local/{change_id}/acceptance.md, "
            f"then run: eh accept {change_id} --decision <ACCEPTED|REJECTED_FIX|REJECTED_PLAN> "
            "--human-quote \"...\" --date YYYY-MM-DD"
        )
    elif stage == "ready_to_close":
        merge_hint = "--no-ff " if ctx.config["require_no_ff"] else ""
        merged_ready = False
        if branch == default_branch and impl_commit and is_ancestor(ctx.toplevel, impl_commit, "HEAD"):
            if ctx.config["require_no_ff"]:
                merge_sha, _ = find_no_ff_merge_commit(
                    ctx.toplevel, default_branch, impl_commit, change_id, recorded_sha
                )
                merged_ready = merge_sha is not None
            else:
                if recorded_sha is not None:
                    merged_ready, _ = _spec_blob_matches_in_commit(
                        ctx.toplevel, impl_commit, change_id, recorded_sha
                    )
                else:
                    merged_ready = True
        if merged_ready:
            next_action = f"Merge verified on '{default_branch}'. Run: eh close {change_id}"
        else:
            next_action = (
                f"On '{default_branch}', run 'git merge {merge_hint}{expected_branch}' "
                f"then run: eh close {change_id}"
            )
    elif stage == "blocked":
        if not _can_resume_from_blocked(state, max_cycles):
            next_action = (
                f"Automatic cycle limit ({cycle}/{max_cycles}) reached. "
                f"Escalate to Human: revise spec.md and run 'eh approve {change_id} ...'."
            )
        else:
            next_action = (
                f"Unblock '{change_id}': either resolve external blocker, commit on '{expected_branch}' "
                f"and run 'eh handoff {change_id} --stage generator --status ready', "
                f"or revise contract and run 'eh approve {change_id} ...'."
            )
    else:
        next_action = f"Inspect unknown stage '{stage}'."

    return {
        "change_id": change_id,
        "title": state.get("title"),
        "stage": stage,
        "revision": state.get("revision"),
        "cycle": cycle,
        "max_cycles": max_cycles,
        "human_authorized_cycle": human_authorized,
        "planner_sha256": recorded_sha,
        "live_spec_sha256": live_spec_sha,
        "spec_matches": spec_matches,
        "implementation_commit": impl_commit,
        "head": head,
        "head_matches": head_matches,
        "branch": branch,
        "expected_branch": expected_branch,
        "working_tree_clean": len(dirty) == 0,
        "dirty_count": len(dirty),
        "eval_verdict": state.get("eval_verdict"),
        "acceptance_status": state.get("acceptance_status"),
        "acceptance_date": state.get("acceptance_date"),
        "local_dir": str(ctx.local_dir(change_id)),
        "spec_path": str(spec_path),
        "latest_human_gate": get_latest_human_gate(state),
        "healthy": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
        "next_action": next_action,
    }


def format_status_text(info: dict[str, Any]) -> str:
    lines: list[str] = []
    gate = info.get("latest_human_gate")
    lines.append("=== Latest Human Gate ===")
    if gate:
        gate_type = gate["type"]
        if gate.get("decision"):
            gate_type = f"{gate_type} ({gate['decision']})"
        lines.append(f"Type:   {gate_type}")
        lines.append(f"Date:   {gate.get('date')}")
        lines.append(f"Source: {gate.get('source')}")
        lines.append(f"Quote:  {gate.get('human_quote')}")
    else:
        lines.append("None (no human approval/acceptance recorded yet)")
    lines.append("=========================")

    lines.append(f"Change:  {info['change_id']}")
    if info.get("title"):
        lines.append(f"Title:   {info['title']}")
    lines.append(f"Stage:   {info['stage']}")
    if "revision" in info:
        cycle_note = " (human REJECTED_FIX override)" if info.get("human_authorized_cycle") else ""
        lines.append(
            f"Rev/Cyc: r{info['revision']} / cycle {info['cycle']}/{info['max_cycles']}{cycle_note}"
        )
    if "branch" in info:
        lines.append(f"Branch:  {info['branch'] or 'DETACHED'} (expected: {info['expected_branch']})")
    if "working_tree_clean" in info:
        wt = "clean" if info["working_tree_clean"] else f"dirty ({info.get('dirty_count', '?')})"
        lines.append(f"Tree:    {wt}")
    if info.get("implementation_commit"):
        hm = ""
        if info.get("head_matches") is True:
            hm = " [HEAD match]"
        elif info.get("head_matches") is False:
            hm = f" [HEAD DRIFT: {info.get('head')}]"
        lines.append(f"Commit:  {info['implementation_commit']}{hm}")
    if info.get("spec_matches") is not None:
        lines.append(f"SpecSHA: {'OK' if info['spec_matches'] else 'MISMATCH'}")
    if info.get("eval_verdict"):
        lines.append(f"Verdict: {info['eval_verdict']}")
    if info.get("acceptance_status"):
        acc_date = f" ({info['acceptance_date']})" if info.get("acceptance_date") else ""
        lines.append(f"Accept:  {info['acceptance_status']}{acc_date}")
    if info.get("issues"):
        lines.append("Issues:")
        for item in info["issues"]:
            lines.append(f"  - [ERROR] {item}")
    if info.get("warnings"):
        lines.append("Warnings:")
        for item in info["warnings"]:
            lines.append(f"  - [WARN]  {item}")
    lines.append(f"Next:    {info['next_action']}")
    return "\n".join(lines)


# --- Subcommand Handlers ---


def cmd_init(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)
    title = (args.title or "").strip()
    if not title:
        raise EhError("--title must be non-empty.")

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(
            f"Change ID '{change_id}' already exists in closed.tsv and cannot be reused."
        )

    ensure_not_file_occupied(ctx.evo_dir, ".evo-specs")
    ensure_not_file_occupied(ctx.changes_dir, ".evo-specs/changes")
    ensure_not_file_occupied(ctx.local_root, ".evo-specs/.local")

    if ctx.change_dir(change_id).exists():
        raise EhError(f"Active change directory already exists: {ctx.change_dir(change_id)}")
    if ctx.local_dir(change_id).exists():
        raise EhError(f"Local state directory already exists: {ctx.local_dir(change_id)}")

    spec_path = ctx.spec_path(change_id)
    write_text_atomic(spec_path, build_spec_skeleton(change_id, title), "spec.md")

    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "change_id": change_id,
        "title": title,
        "stage": "planner_draft",
        "revision": 0,
        "cycle": 0,
        "planner_sha256": None,
        "implementation_commit": None,
        "eval_verdict": None,
        "acceptance_status": None,
        "acceptance_date": None,
        "events": [
            {
                "type": "init",
                "timestamp": utc_now_iso(),
                "title": title,
            }
        ],
    }
    write_state(ctx.state_path(change_id), state)

    print(f"Initialized change '{change_id}' (stage=planner_draft).")
    print(f"Spec:  {spec_path}")
    print(f"State: {ctx.state_path(change_id)}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    target_id = args.change_id

    if target_id:
        validate_change_id(target_id)
        info = inspect_change_status(ctx, target_id)
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(format_status_text(info))
        return 0

    active_ids = list_active_change_ids(ctx)
    if not active_ids:
        payload = {"active_changes": [], "message": "No active changes."}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("No active changes.")
        return 0

    # Auto-select if current branch matches an active change, or only one active change exists.
    branch = get_current_branch(ctx.toplevel)
    prefix = ctx.config["branch_prefix"]
    selected_id: str | None = None
    if branch and branch.startswith(prefix):
        candidate = branch[len(prefix) :]
        if candidate in active_ids:
            selected_id = candidate
    if selected_id is None and len(active_ids) == 1:
        selected_id = active_ids[0]

    if selected_id is not None:
        info = inspect_change_status(ctx, selected_id)
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(format_status_text(info))
        return 0

    summaries = [inspect_change_status(ctx, cid) for cid in active_ids]
    if args.json:
        print(json.dumps({"active_changes": summaries}, ensure_ascii=False, indent=2))
    else:
        print(f"Multiple active changes ({len(summaries)}). Specify <id> for details:")
        for item in summaries:
            health = "OK" if item["healthy"] else f"{len(item['issues'])} issue(s)"
            print(f"  - {item['change_id']}  stage={item['stage']}  [{health}]")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(
            f"Change '{change_id}' is already closed in closed.tsv and cannot be re-approved."
        )

    state = read_state(ctx.state_path(change_id), expected_change_id=change_id)

    allowed_approve_stages = (
        "planner_draft",
        "generator",
        "evaluator",
        "acceptance",
        "blocked",
    )
    if state["stage"] not in allowed_approve_stages:
        raise EhError(
            f"Cannot approve '{change_id}' in stage '{state['stage']}' "
            f"(allowed: {', '.join(allowed_approve_stages)})."
        )

    branch = get_current_branch(ctx.toplevel)
    allowed_branches = {ctx.config["default_branch"], ctx.expected_branch(change_id)}
    if branch not in allowed_branches:
        raise EhError(
            f"Cannot approve on branch '{branch or 'DETACHED'}'. "
            f"Allowed branches: {', '.join(sorted(allowed_branches))}."
        )

    spec_path = ctx.spec_path(change_id)
    spec_sha, ac_ids = validate_spec_for_approval(spec_path)

    quote, valid_date, source = verify_human_gate(
        ctx, "approve", change_id, args.human_quote, args.date
    )

    new_revision = int(state.get("revision", 0)) + 1
    state["revision"] = new_revision
    state["cycle"] = 1
    state["stage"] = "generator"
    state["planner_sha256"] = spec_sha
    state["implementation_commit"] = None
    state["eval_verdict"] = None
    state["acceptance_status"] = None
    state["acceptance_date"] = None
    state.setdefault("events", []).append(
        {
            "type": "approve",
            "timestamp": utc_now_iso(),
            "revision": new_revision,
            "cycle": 1,
            "planner_sha256": spec_sha,
            "ac_ids": ac_ids,
            "human_quote": quote,
            "date": valid_date,
            "source": source,
        }
    )
    write_state(ctx.state_path(change_id), state)

    print(
        f"Approved '{change_id}' (revision={new_revision}, cycle=1, ACs={len(ac_ids)}, "
        f"source={source}) -> stage=generator."
    )
    return 0


def cmd_handoff(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(f"Change '{change_id}' is already closed in closed.tsv.")

    state = read_state(ctx.state_path(change_id), expected_change_id=change_id)
    stage_arg = args.stage

    if stage_arg == "generator":
        if args.verdict is not None:
            raise EhError("--verdict is only valid with --stage evaluator.")
        gen_status = args.status or "ready"
        return _handoff_generator(ctx, change_id, state, gen_status)
    if stage_arg == "evaluator":
        if args.status is not None:
            raise EhError("--status is only valid with --stage generator.")
        if not args.verdict:
            raise EhError("--verdict is required with --stage evaluator.")
        return _handoff_evaluator(ctx, change_id, state, args.verdict)

    raise EhError(f"Unsupported handoff stage: {stage_arg}")


def _verify_spec_unchanged(ctx: RepoContext, change_id: str, state: dict[str, Any]) -> str:
    spec_path = ctx.spec_path(change_id)
    if not spec_path.exists():
        raise EhError(f"spec.md missing: {spec_path}")
    recorded_sha = state.get("planner_sha256")
    if not recorded_sha:
        raise EhError("No approved planner_sha256 recorded. Run 'eh approve' first.")
    text = read_utf8_text(spec_path, "spec.md")
    live_sha = compute_spec_sha256_from_text(text)
    if live_sha != recorded_sha:
        raise EhError(
            "spec.md was modified after approval (planner_sha256 mismatch). "
            "Restore spec.md or re-approve the revised contract with 'eh approve'."
        )
    return text


def _require_expected_branch_and_clean(ctx: RepoContext, change_id: str) -> str:
    expected = ctx.expected_branch(change_id)
    branch = get_current_branch(ctx.toplevel)
    if branch != expected:
        raise EhError(
            f"Branch mismatch: currently on '{branch or 'DETACHED'}', expected '{expected}'."
        )
    dirty = get_dirty_entries(ctx.toplevel)
    if dirty:
        raise EhError(
            f"Working tree must be clean before handoff ({len(dirty)} dirty item(s))."
        )
    return branch


def _handoff_generator(
    ctx: RepoContext, change_id: str, state: dict[str, Any], gen_status: str
) -> int:
    if state["stage"] not in ("generator", "blocked"):
        raise EhError(
            f"Generator handoff requires stage 'generator' or 'blocked' (current: '{state['stage']}')."
        )

    _verify_spec_unchanged(ctx, change_id, state)
    branch = _require_expected_branch_and_clean(ctx, change_id)

    head = get_head_sha(ctx.toplevel)
    if not head:
        raise EhError("Repository has no commits yet; cannot verify committed spec.md.")
    verify_spec_in_commit(ctx, change_id, head, state["planner_sha256"], "HEAD")

    require_non_empty_note(ctx.note_path(change_id, "generator.md"), "generator")

    max_cycles = ctx.config["max_cycles"]
    cycle = int(state.get("cycle", 0))
    human_authorized = is_human_authorized_cycle(state)

    if gen_status == "ready":
        if (
            state["stage"] == "blocked"
            and state.get("eval_verdict") == "FAIL_FIXABLE"
            and cycle >= max_cycles
        ):
            raise EhError(
                f"Automatic cycle limit ({cycle}/{max_cycles}) was exhausted after FAIL_FIXABLE. "
                "Cannot resume directly; escalate to Human and re-approve via 'eh approve'."
            )
        if cycle < 1:
            raise EhError("Invalid cycle count (< 1). Run 'eh approve' first.")
        if cycle > max_cycles and not human_authorized:
            raise EhError(
                f"Cycle {cycle} exceeds max_cycles ({max_cycles}) without human REJECTED_FIX."
            )

        state["implementation_commit"] = head
        state["stage"] = "evaluator"
        state["eval_verdict"] = None
        state["acceptance_status"] = None
        state.setdefault("events", []).append(
            {
                "type": "handoff_generator",
                "status": "ready",
                "timestamp": utc_now_iso(),
                "revision": state["revision"],
                "cycle": cycle,
                "branch": branch,
                "implementation_commit": head,
            }
        )
        write_state(ctx.state_path(change_id), state)
        print(
            f"Generator handoff ready for '{change_id}' "
            f"(r{state['revision']} cycle={cycle}, commit={head}) -> stage=evaluator."
        )
        return 0

    # gen_status == "blocked"
    state["stage"] = "blocked"
    state.setdefault("events", []).append(
        {
            "type": "handoff_generator",
            "status": "blocked",
            "timestamp": utc_now_iso(),
            "revision": state["revision"],
            "cycle": cycle,
            "branch": branch,
        }
    )
    write_state(ctx.state_path(change_id), state)
    print(f"Generator marked '{change_id}' as blocked -> stage=blocked.")
    return 0


def _handoff_evaluator(
    ctx: RepoContext, change_id: str, state: dict[str, Any], verdict: str
) -> int:
    if state["stage"] != "evaluator":
        raise EhError(
            f"Evaluator handoff requires stage 'evaluator' (current: '{state['stage']}')."
        )

    spec_text = _verify_spec_unchanged(ctx, change_id, state)
    _require_expected_branch_and_clean(ctx, change_id)

    impl_commit = state.get("implementation_commit")
    head = get_head_sha(ctx.toplevel)
    if not impl_commit or head != impl_commit:
        raise EhError(
            f"HEAD drift detected: HEAD is '{head or 'NONE'}', "
            f"expected implementation_commit '{impl_commit}'."
        )
    verify_spec_in_commit(
        ctx, change_id, impl_commit, state["planner_sha256"], "implementation_commit"
    )

    eval_text = require_non_empty_note(ctx.note_path(change_id, "evaluator.md"), "evaluator")
    required_acs = extract_ac_ids(spec_text)
    if not required_acs:
        raise EhError("spec.md contains no valid visible AC entries.")
    covered_acs = parse_evaluator_ac_coverage(eval_text)
    missing_acs = [ac for ac in required_acs if ac not in covered_acs]
    if missing_acs:
        raise EhError(
            "evaluator.md must provide a visible entry with non-empty conclusion for every AC "
            f"in spec.md (outside comments/code blocks). Missing or empty: {', '.join(missing_acs)}"
        )

    old_cycle = int(state["cycle"])
    max_cycles = ctx.config["max_cycles"]

    state["eval_verdict"] = verdict
    if verdict == "PASS":
        new_stage = "acceptance"
        new_cycle = old_cycle
    elif verdict == "FAIL_FIXABLE":
        if old_cycle < max_cycles:
            new_stage = "generator"
            new_cycle = old_cycle + 1
        else:
            new_stage = "blocked"
            new_cycle = old_cycle
    elif verdict == "BLOCKED":
        new_stage = "blocked"
        new_cycle = old_cycle
    elif verdict == "FAIL_PLAN":
        new_stage = "planner_draft"
        new_cycle = old_cycle
    else:
        raise EhError(f"Unsupported verdict: {verdict}")

    state["stage"] = new_stage
    state["cycle"] = new_cycle
    state.setdefault("events", []).append(
        {
            "type": "handoff_evaluator",
            "verdict": verdict,
            "timestamp": utc_now_iso(),
            "revision": state["revision"],
            "cycle": old_cycle,
            "next_cycle": new_cycle,
            "next_stage": new_stage,
            "implementation_commit": impl_commit,
        }
    )
    write_state(ctx.state_path(change_id), state)

    print(
        f"Evaluator recorded verdict={verdict} for '{change_id}' "
        f"(r{state['revision']} cycle {old_cycle}->{new_cycle}) -> stage={new_stage}."
    )
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(f"Change '{change_id}' is already closed in closed.tsv.")

    state = read_state(ctx.state_path(change_id), expected_change_id=change_id)

    if state["stage"] != "acceptance":
        raise EhError(
            f"Accept requires stage 'acceptance' (current: '{state['stage']}')."
        )

    _verify_spec_unchanged(ctx, change_id, state)
    _require_expected_branch_and_clean(ctx, change_id)

    impl_commit = state.get("implementation_commit")
    head = get_head_sha(ctx.toplevel)
    if not impl_commit or head != impl_commit:
        raise EhError(
            f"HEAD drift detected: HEAD is '{head or 'NONE'}', "
            f"expected implementation_commit '{impl_commit}'."
        )
    verify_spec_in_commit(
        ctx, change_id, impl_commit, state["planner_sha256"], "implementation_commit"
    )

    require_non_empty_note(ctx.note_path(change_id, "acceptance.md"), "acceptance")

    decision = args.decision
    quote, valid_date, source = verify_human_gate(
        ctx, f"accept ({decision})", change_id, args.human_quote, args.date
    )

    old_cycle = int(state["cycle"])
    state["acceptance_status"] = decision

    if decision == "ACCEPTED":
        new_stage = "ready_to_close"
        new_cycle = old_cycle
        state["acceptance_date"] = valid_date
    elif decision == "REJECTED_FIX":
        new_stage = "generator"
        new_cycle = old_cycle + 1
        state["eval_verdict"] = None
        state["acceptance_date"] = None
    elif decision == "REJECTED_PLAN":
        new_stage = "planner_draft"
        new_cycle = old_cycle
        state["eval_verdict"] = None
        state["acceptance_date"] = None
    else:
        raise EhError(f"Unsupported acceptance decision: {decision}")

    state["stage"] = new_stage
    state["cycle"] = new_cycle
    state.setdefault("events", []).append(
        {
            "type": "accept",
            "decision": decision,
            "timestamp": utc_now_iso(),
            "revision": state["revision"],
            "cycle": old_cycle,
            "next_cycle": new_cycle,
            "next_stage": new_stage,
            "implementation_commit": impl_commit,
            "human_quote": quote,
            "date": valid_date,
            "source": source,
        }
    )
    write_state(ctx.state_path(change_id), state)

    print(
        f"Acceptance recorded decision={decision} for '{change_id}' "
        f"(date={valid_date}, source={source}) -> stage={new_stage}."
    )
    return 0


def _preflight_delete_branch(ctx: RepoContext, target_branch: str, default_branch: str) -> None:
    """Validate that target_branch exists, is not checked out in any worktree, and is safely merged."""
    if target_branch == default_branch:
        raise EhError(f"Cannot delete default_branch '{default_branch}'.")

    ref_full = f"refs/heads/{target_branch}"
    ref_check = run_git(
        ["show-ref", "--verify", "--quiet", ref_full],
        cwd=ctx.toplevel,
        check=False,
    )
    if ref_check.returncode != 0:
        raise EhError(
            f"--delete-branch specified, but local branch '{target_branch}' does not exist."
        )

    for wt in list_worktrees(ctx.toplevel):
        if wt.get("branch") == ref_full:
            raise EhError(
                f"Cannot delete branch '{target_branch}': it is currently checked out in "
                f"worktree '{wt['path']}'. Remove or switch that worktree before closing."
            )

    if not is_ancestor(ctx.toplevel, target_branch, "HEAD"):
        raise EhError(
            f"Cannot safely delete branch '{target_branch}': it is not fully merged into '{default_branch}'."
        )


def cmd_close(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(f"Change '{change_id}' is already recorded in closed.tsv.")

    state = read_state(ctx.state_path(change_id), expected_change_id=change_id)

    if state["stage"] != "ready_to_close":
        raise EhError(
            f"Close requires stage 'ready_to_close' (current: '{state['stage']}')."
        )

    default_branch = ctx.config["default_branch"]
    branch = get_current_branch(ctx.toplevel)
    if branch != default_branch:
        raise EhError(
            f"Close must run on default_branch '{default_branch}' "
            f"(current: '{branch or 'DETACHED'}')."
        )

    dirty = get_dirty_entries(ctx.toplevel)
    if dirty:
        raise EhError(
            f"Working tree must be clean before closing ({len(dirty)} dirty item(s))."
        )

    impl_commit = state.get("implementation_commit")
    if not impl_commit or not SHA40_RE.match(impl_commit):
        raise EhError("Valid implementation_commit is missing in state.json.")

    recorded_sha = state.get("planner_sha256")
    if not recorded_sha:
        raise EhError("Valid planner_sha256 is missing in state.json.")

    if not is_ancestor(ctx.toplevel, impl_commit, "HEAD"):
        raise EhError(
            f"implementation_commit '{impl_commit}' is not an ancestor of current HEAD. "
            "Merge the change branch first (squash/cherry-pick is not accepted)."
        )

    accepted_date = validate_iso_date(state.get("acceptance_date"))

    # Verify spec.md exists and matches approved SHA in implementation_commit
    verify_spec_in_commit(ctx, change_id, impl_commit, recorded_sha, "implementation_commit")

    no_ff_merge, merge_reject_reason = find_no_ff_merge_commit(
        ctx.toplevel, default_branch, impl_commit, change_id, recorded_sha
    )
    if ctx.config["require_no_ff"]:
        if not no_ff_merge:
            detail = f" Detail: {merge_reject_reason}" if merge_reject_reason else ""
            raise EhError(
                f"require_no_ff is true, but no valid first-parent two-parent merge commit bringing "
                f"'{impl_commit}' into '{default_branch}' was found "
                f"(fast-forward/squash/side-branch/'-s ours'/altered-spec rejected).{detail}"
            )
        merge_sha = no_ff_merge
    else:
        merge_sha = no_ff_merge or impl_commit

    # Always verify merge_sha tree itself preserves the approved spec.md blob.
    verify_spec_in_commit(ctx, change_id, merge_sha, recorded_sha, "merge_sha")

    spec_path = ctx.spec_path(change_id)
    if spec_path.exists():
        _verify_spec_unchanged(ctx, change_id, state)

    if ctx.closed_tsv.exists() and not ctx.closed_tsv.is_file():
        raise EhError(f"Cannot update closed.tsv: non-file exists at {ctx.closed_tsv}")

    target_branch = ctx.expected_branch(change_id)
    if args.delete_branch:
        _preflight_delete_branch(ctx, target_branch, default_branch)

    # All pre-flight checks passed. Remove changes/<id>/ before deleting the branch
    # (so readonly/locked file errors on Windows never leave the branch already deleted),
    # and remove .local/<id>/ LAST.
    # 1. Remove .evo-specs/changes/<id>/
    change_dir = ctx.change_dir(change_id)
    if change_dir.exists():
        try:
            shutil.rmtree(change_dir)
        except OSError as exc:
            raise EhError(f"Failed to remove change directory {change_dir}: {exc}") from exc

    # 2. Safely delete branch after changes/<id>/ removal succeeds
    branch_deleted = False
    if args.delete_branch:
        run_git(["branch", "-d", target_branch], cwd=ctx.toplevel)
        branch_deleted = True

    # 3. Atomically append to closed.tsv
    summary = str(state.get("title") or change_id)
    append_closed_ledger(ctx.closed_tsv, change_id, accepted_date, merge_sha, summary)

    # 4. Remove .evo-specs/.local/<id>/ LAST (unless --keep-local)
    local_dir = ctx.local_dir(change_id)
    local_removed = False
    if not args.keep_local and local_dir.exists():
        try:
            shutil.rmtree(local_dir)
        except OSError as exc:
            raise EhError(f"Failed to remove local state directory {local_dir}: {exc}") from exc
        local_removed = True

    print(f"Closed '{change_id}' (accepted_date={accepted_date}, merge_sha={merge_sha}).")
    print(f"Ledger updated: {ctx.closed_tsv}")
    print(f"Local state:    {'removed' if local_removed else 'kept (--keep-local)'}")
    if branch_deleted:
        print(f"Branch deleted: {target_branch}")
    print("Note: eh close does not auto-commit. Review git status and commit manually.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)
    entry = find_authoritative_closed_entry(ctx, change_id)
    if entry is None:
        raise EhError(f"Change '{change_id}' not found in closed.tsv.")

    merge_sha = entry["merge_sha"]
    rel_spec = f".evo-specs/changes/{change_id}/spec.md"

    raw = read_git_blob_bytes(ctx.toplevel, merge_sha, rel_spec)
    if raw is None:
        raise EhError(
            f"Unable to locate '{rel_spec}' blob at merge_sha '{merge_sha}'."
        )

    if hasattr(sys.stdout, "buffer"):
        sys.stdout.flush()
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
    else:
        sys.stdout.write(raw.decode("utf-8", errors="replace"))
    return 0


def cmd_adopt(args: argparse.Namespace) -> int:
    ctx = resolve_repo_context()
    change_id = validate_change_id(args.change_id)

    if find_authoritative_closed_entry(ctx, change_id) is not None:
        raise EhError(f"Change '{change_id}' is already closed in closed.tsv.")

    spec_path = ctx.spec_path(change_id)
    if not spec_path.exists():
        raise EhError(f"Cannot adopt '{change_id}': spec.md not found at {spec_path}.")

    state_path = ctx.state_path(change_id)
    if state_path.exists():
        raise EhError(f"Local state already exists at {state_path}; adopt not needed.")

    spec_text = read_utf8_text(spec_path, "spec.md")
    title = extract_title_from_spec(spec_text, fallback=change_id)
    spec_sha = compute_spec_sha256_from_text(spec_text)
    branch = get_current_branch(ctx.toplevel)

    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "change_id": change_id,
        "title": title,
        "stage": "planner_draft",
        "revision": 0,
        "cycle": 0,
        "planner_sha256": None,
        "implementation_commit": None,
        "eval_verdict": None,
        "acceptance_status": None,
        "acceptance_date": None,
        "events": [
            {
                "type": "adopt",
                "timestamp": utc_now_iso(),
                "branch": branch,
                "spec_sha256_at_adopt": spec_sha,
            }
        ],
    }
    write_state(state_path, state)

    print(f"Adopted '{change_id}' from {spec_path} -> stage=planner_draft.")
    print(f"State created: {state_path}")
    print(f"Next: run 'eh approve {change_id} --human-quote \"...\" --date YYYY-MM-DD' to lock contract.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eh",
        description="evolution-harness v2 CLI state machine and contract gate.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new change spec and local state.")
    p_init.add_argument("change_id", help="Unique change identifier.")
    p_init.add_argument("--title", required=True, help="Human-readable change title.")
    p_init.set_defaults(func=cmd_init)

    p_status = sub.add_parser("status", help="Read-only health check and next-step route.")
    p_status.add_argument("change_id", nargs="?", help="Optional change ID.")
    p_status.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_status.set_defaults(func=cmd_status)

    p_approve = sub.add_parser("approve", help="Human gate: approve spec.md contract.")
    p_approve.add_argument("change_id", help="Change ID.")
    p_approve.add_argument("--human-quote", default=None, help="Verbatim human approval quote.")
    p_approve.add_argument("--date", default=None, help="Approval date (YYYY-MM-DD).")
    p_approve.set_defaults(func=cmd_approve)

    p_handoff = sub.add_parser("handoff", help="Agent stage handoff (generator or evaluator).")
    p_handoff.add_argument("change_id", help="Change ID.")
    p_handoff.add_argument(
        "--stage", required=True, choices=("generator", "evaluator"), help="Handoff stage."
    )
    p_handoff.add_argument(
        "--status", choices=GEN_STATUSES, default=None, help="Generator status (ready|blocked)."
    )
    p_handoff.add_argument(
        "--verdict", choices=EVAL_VERDICTS, default=None, help="Evaluator verdict."
    )
    p_handoff.set_defaults(func=cmd_handoff)

    p_accept = sub.add_parser("accept", help="Human gate: record final acceptance decision.")
    p_accept.add_argument("change_id", help="Change ID.")
    p_accept.add_argument(
        "--decision", required=True, choices=ACCEPT_DECISIONS, help="Acceptance decision."
    )
    p_accept.add_argument("--human-quote", default=None, help="Verbatim human acceptance quote.")
    p_accept.add_argument("--date", default=None, help="Acceptance date (YYYY-MM-DD).")
    p_accept.set_defaults(func=cmd_accept)

    p_close = sub.add_parser("close", help="Close an accepted and merged change.")
    p_close.add_argument("change_id", help="Change ID.")
    p_close.add_argument(
        "--delete-branch",
        action="store_true",
        help="Safely delete merged branch with 'git branch -d'.",
    )
    p_close.add_argument(
        "--keep-local",
        action="store_true",
        help="Preserve .evo-specs/.local/<id>/ instead of deleting it.",
    )
    p_close.set_defaults(func=cmd_close)

    p_show = sub.add_parser("show", help="Show archived approved spec.md from closed.tsv.")
    p_show.add_argument("change_id", help="Closed change ID.")
    p_show.set_defaults(func=cmd_show)

    p_adopt = sub.add_parser(
        "adopt", help="Reconstruct missing local state.json from existing spec.md."
    )
    p_adopt.add_argument("change_id", help="Change ID.")
    p_adopt.set_defaults(func=cmd_adopt)

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return int(args.func(args))
    except EhError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
