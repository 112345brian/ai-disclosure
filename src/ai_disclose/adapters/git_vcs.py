"""Git, via the `git` command line. Implements app.ports.Vcs."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..domain.errors import DisclosureError
from ..domain.models import BlameLine, RawCommit


def _run_git(*args, cwd=None, check=True) -> str:
    # The environment is inherited on purpose: inside a hook, GIT_INDEX_FILE
    # points at the index being committed (matters for `git commit -a`).
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    if check and r.returncode != 0:
        raise DisclosureError(r.stderr.strip() or f"git {' '.join(args)} failed")
    return r.stdout


def find_root(cwd=None) -> Path:
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise DisclosureError("not inside a git repository (run `git init` first)")
    return Path(r.stdout.strip()).resolve()


class GitVcs:
    def __init__(self, root: Path):
        self.root = root

    def _git(self, *args, check=True) -> str:
        return _run_git(*args, cwd=self.root, check=check)

    def hooks_dir(self) -> Path:
        p = Path(self._git("rev-parse", "--git-path", "hooks").strip())
        return p if p.is_absolute() else self.root / p

    def commit_message_file(self, path: str) -> str:
        return Path(path).read_text(encoding="utf-8")

    def head(self) -> Optional[str]:
        return self._git("rev-parse", "--verify", "-q", "HEAD", check=False).strip() or None

    def in_special_operation(self) -> bool:
        gd = Path(self._git("rev-parse", "--absolute-git-dir").strip())
        return any((gd / n).exists() for n in
                   ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD"))

    def staged_added_lines(self, ignore_prefix: str) -> Dict[str, List[Tuple[int, str]]]:
        out = self._git("-c", "core.quotepath=false", "diff", "--cached", "-U0", "--no-color",
                        "--no-ext-diff", "--diff-filter=ACMR", check=False)
        files: Dict[str, List[Tuple[int, str]]] = {}
        cur, n = None, 0
        for line in out.splitlines():
            if line.startswith("+++ "):
                p = line[4:]
                cur = None if p == "/dev/null" else p[2:] if p.startswith("b/") else p
                if cur and cur.startswith(ignore_prefix):
                    cur = None
                if cur:
                    files.setdefault(cur, [])
            elif line.startswith("@@"):
                m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
                n = int(m.group(1)) if m else 0
            elif cur and line.startswith("+") and not line.startswith("+++"):
                files[cur].append((n, line[1:]))
                n += 1
        return files

    def stage(self, paths: Sequence[str]) -> None:
        if paths:
            self._git("add", "--", *paths)

    def unstage(self, paths: Sequence[str]) -> None:
        if paths:
            self._git("rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", *paths, check=False)

    def commits(self, since: Optional[str]) -> List[RawCommit]:
        if self.head() is None:
            return []
        scope = None
        if since:
            r = subprocess.run(["git", "rev-list", f"{since}..HEAD"], cwd=self.root,
                               capture_output=True, text=True)
            if r.returncode == 0:
                scope = set(r.stdout.split())
        raw = self._git("log", "--reverse", "--format=%H%x1f%aI%x1f%s%x1f%P%x1f%B%x1e")
        out = []
        for rec in raw.split("\x1e"):
            rec = rec.strip("\n")
            if not rec.strip():
                continue
            sha, date, subject, parents, body = rec.split("\x1f", 4)
            sha = sha.strip()
            out.append(RawCommit(sha, date, subject, body, scope is None or sha in scope,
                                 len(parents.split()) > 1))
        return out

    def exists_at(self, sha: str, path: str) -> bool:
        return subprocess.run(["git", "cat-file", "-e", f"{sha}:{path}"], cwd=self.root,
                              capture_output=True).returncode == 0

    def committed_files(self, prefix: str) -> List[str]:
        if self.head() is None:
            return []
        return self._git("ls-tree", "-r", "--name-only", "HEAD", "--", prefix,
                         check=False).splitlines()

    def modified_or_deleted_in_history(self, prefix: str) -> List[Tuple[str, str]]:
        out = self._git("log", "--diff-filter=MD", "--name-only", "--format=@@%h", "--", prefix,
                        check=False)
        res, cur = [], None
        for line in out.splitlines():
            if line.startswith("@@"):
                cur = line[2:]
            elif line.strip():
                res.append((cur, line.strip()))
        return res

    def uncommitted(self, paths: Sequence[str]) -> List[str]:
        return [l.strip() for l in
                self._git("status", "--porcelain", "--", *paths, check=False).splitlines()]

    def added_lines_by_commit(self, ignore_prefix: str) -> Dict[str, int]:
        out = self._git("log", "--numstat", "--format=@@%H", "--no-merges", check=False)
        res, cur = {}, None
        for line in out.splitlines():
            if line.startswith("@@"):
                cur = line[2:]
                res[cur] = 0
            elif cur and "\t" in line:
                a, _, p = line.split("\t", 2)
                if a.isdigit() and not p.startswith(ignore_prefix):
                    res[cur] += int(a)
        return res

    def blame(self, path: str) -> List[BlameLine]:
        out = self._git("blame", "--line-porcelain", "--", path)
        rows, cur = [], None
        for line in out.splitlines():
            m = re.match(r"^([0-9a-f]{40}) (\d+) (\d+)", line)
            if m:
                cur = {"sha": m.group(1), "orig": int(m.group(2)), "line": int(m.group(3)),
                       "file": path}
            elif line.startswith("filename ") and cur:
                cur["file"] = line[9:]
            elif line.startswith("\t") and cur:
                rows.append(BlameLine(cur["sha"], cur["orig"], cur["line"], cur["file"], line[1:]))
                cur = None
        return rows

    def head_message(self) -> str:
        return self._git("log", "-1", "--format=%B", "HEAD")

    def rewrite_trailers(self, message_file: str, trailers: Sequence[Tuple[str, str]]) -> None:
        args = ["interpret-trailers", "--in-place", "--if-exists", "replace", "--if-missing", "add"]
        for k, v in trailers:
            args += ["--trailer", f"{k}: {v}"]
        self._git(*args, message_file)
