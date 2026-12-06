"""Git, via the `git` command line. Implements app.ports.Vcs."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..domain.errors import DisclosureError
from ..domain.models import RawCommit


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
        return [ln.strip() for ln in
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

    NOTES_REF = "ai"   # git-ai's notes ref: refs/notes/ai

    def authorship_notes(self) -> Dict[str, str]:
        """git-ai's note for every commit that has one, in a single git call."""
        out = self._git("log", f"--notes={self.NOTES_REF}", "--format=@@%H%x1f%N%x1e", check=False)
        res = {}
        for rec in out.split("\x1e"):
            sha, _, note = rec.strip("\n").partition("\x1f")
            sha = sha.removeprefix("@@").strip()
            if sha and note.strip():
                res[sha] = note
        return res

    def changed_files_by_commit(self) -> Dict[str, List[str]]:
        out = self._git("-c", "core.quotepath=false", "log", "--name-only", "--no-merges",
                        "--format=@@%H", check=False)
        res: Dict[str, List[str]] = {}
        cur = None
        for line in out.splitlines():
            if line.startswith("@@"):
                cur = line[2:]
                res[cur] = []
            elif cur and line.strip():
                res[cur].append(line.strip())
        return res

    def added_lines(self, ignore_prefix: str) -> Dict[str, Dict[str, List[Tuple[int, str]]]]:
        """For every non-merge commit: the lines it added, per file, with their line numbers."""
        out = self._git("-c", "core.quotepath=false", "log", "--no-merges", "-p", "-U0", "--no-color",
                        "--no-ext-diff", "--diff-filter=ACMR", "--format=@@%H", check=False)
        res: Dict[str, Dict[str, List[Tuple[int, str]]]] = {}
        sha = path = None
        n = old_left = new_left = 0   # inside a hunk every line is content, whatever it starts with
        for line in out.splitlines():
            if old_left or new_left:
                if line.startswith("+") and new_left:
                    new_left -= 1
                    if path and sha:
                        res[sha][path].append((n, line[1:]))
                    n += 1
                    continue
                if line.startswith("-") and old_left:
                    old_left -= 1
                    continue
                if line.startswith("\\"):   # "\ No newline at end of file"
                    continue
                old_left = new_left = 0
            if re.fullmatch(r"@@[0-9a-f]{40}", line):
                sha, path = line[2:], None
                res[sha] = {}
            elif line.startswith("+++ "):
                p = line[4:].rstrip("\t")   # git pads paths that contain spaces with a tab
                path = None if p == "/dev/null" else p[2:] if p.startswith("b/") else p
                if path and path.startswith(ignore_prefix):
                    path = None
                if path and sha:
                    res[sha].setdefault(path, [])
            elif line.startswith("@@"):
                m = re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))?", line)
                if m:
                    old_left = 1 if m.group(1) is None else int(m.group(1))
                    n = int(m.group(2))
                    new_left = 1 if m.group(3) is None else int(m.group(3))
        return res

    def attribution_status(self) -> Tuple[bool, str]:
        """Is git-ai installed and wired into git? Its daemon listens through git's trace2 config."""
        if not shutil.which("git-ai"):
            return False, "git-ai is not installed (https://usegitai.com): lines the AI wrote will not be attributed"
        target = self._git("config", "--get", "trace2.eventTarget", check=False).strip()
        if "git-ai" not in target:
            return False, "git-ai is installed but not set up for git; run `git-ai install-hooks`"
        sock = re.match(r"af_unix:(?:stream:|dgram:)?(.+)", target)
        if sock and not Path(sock.group(1)).exists():
            return False, "git-ai is set up but its background service is not running"
        return True, "git-ai is recording"

    def head_message(self) -> str:
        return self._git("log", "-1", "--format=%B", "HEAD")

    def rewrite_trailers(self, message_file: str, trailers: Sequence[Tuple[str, str]]) -> None:
        args = ["interpret-trailers", "--in-place", "--if-exists", "replace", "--if-missing", "add"]
        for k, v in trailers:
            args += ["--trailer", f"{k}: {v}"]
        self._git(*args, message_file)
