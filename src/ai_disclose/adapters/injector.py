"""Putting ai-disclose into a project. Implements app.ports.Injector.

  git hooks            pre-commit, commit-msg, post-commit      (local, not cloned)
  Claude Code hooks    capture + tutor-mode guard               (.claude/settings.local.json)
  agent instructions   the full block in AGENTS.md; CLAUDE.md just imports it
                       GEMINI.md, .github/copilot-instructions.md
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import List

from ..app.ports import HookSetup
from ..domain.errors import DisclosureError
from .claude_code import GUARD_MATCHER
from . import agent_instructions

BEGIN = "# >>> ai-disclose >>>"
END = "# <<< ai-disclose <<<"
MD_BEGIN = "<!-- >>> ai-disclose >>> -->"
MD_END = "<!-- <<< ai-disclose <<< -->"
GIT_HOOKS = ("pre-commit", "commit-msg", "post-commit")
CLAUDE_MARKS = ("ai_disclose capture", "ai_disclose guard")
ALWAYS = ("AGENTS.md",)        # the one real copy; works across tools
POINTER = "CLAUDE.md"          # Claude Code reads AGENTS.md only through this import
PRE_COMMIT_CONFIG = ".pre-commit-config.yaml"
REPO_URL = "https://github.com/112345brian/ai-disclosure"
RBUILDIGNORE = ("^AGENTS\\.md$", "^CLAUDE\\.md$", "^\\.ai-disclosure$", "^\\.claude$", "^\\.pre-commit-config\\.yaml$")
IF_PRESENT = ("GEMINI.md", ".github/copilot-instructions.md", ".cursorrules")


def _py() -> str:
    return shlex.quote(sys.executable)


def _strip(text: str, begin: str, end: str) -> str:
    return re.sub(r"[ \t]*" + re.escape(begin) + r".*?" + re.escape(end) + r"\n*", "", text, flags=re.S)


class ProjectInjector:
    def __init__(self, root: Path, hooks_dir: Path):
        self.root = root
        self.hooks_dir = hooks_dir

    # ---- git hooks
    def install_git_hooks(self, use_pre_commit: bool = False) -> HookSetup:
        """pre-commit when asked, or when the project already has a config; otherwise plain git hooks.
        Whichever is chosen, the other's artifacts are removed so a hook never runs twice."""
        if use_pre_commit or (self.root / PRE_COMMIT_CONFIG).exists():
            self._remove_git_hooks()
            return self._install_pre_commit()
        d = self.hooks_dir
        d.mkdir(parents=True, exist_ok=True)
        for name in GIT_HOOKS:
            p = d / name
            text = _strip(p.read_text(encoding="utf-8"), BEGIN, END) if p.exists() else "#!/bin/sh\n"
            block = (f"{BEGIN}\n# Managed by ai-disclose (remove with `ai-disclose uninstall`).\n"
                     f'if [ -x {_py()} ]; then {_py()} -m ai_disclose hook {name} "$@" || exit $?; fi\n'
                     f"{END}\n")
            first, _, rest = text.partition("\n")
            text = (first + "\n" + block + rest) if first.startswith("#!") else ("#!/bin/sh\n" + block + text)
            p.write_text(text, encoding="utf-8")
            p.chmod(0o755)
        return HookSetup(list(GIT_HOOKS), [])

    def _remove_git_hooks(self) -> int:
        n = 0
        for name in GIT_HOOKS:
            p = self.hooks_dir / name
            if p.exists() and BEGIN in p.read_text(encoding="utf-8"):
                rest = _strip(p.read_text(encoding="utf-8"), BEGIN, END)
                if rest.strip() in ("", "#!/bin/sh"):
                    p.unlink()
                else:
                    p.write_text(rest, encoding="utf-8")
                n += 1
        return n

    def _remove_pre_commit(self) -> int:
        cfg = self.root / PRE_COMMIT_CONFIG
        if not cfg.exists() or BEGIN not in cfg.read_text(encoding="utf-8"):
            return 0
        rest = _strip(cfg.read_text(encoding="utf-8"), BEGIN, END).strip()
        if rest in ("", "repos:"):
            cfg.unlink()
        else:
            cfg.write_text(rest + "\n", encoding="utf-8")
        return 1

    def _install_pre_commit(self) -> HookSetup:
        """Declare the hooks in .pre-commit-config.yaml (committed, so every clone gets them with a
        plain `pre-commit install`) instead of writing .git/hooks ourselves. A config we cannot
        extend safely is refused: a record with no stamping hook would be silently incomplete."""
        p = self.root / PRE_COMMIT_CONFIG
        text = _strip(p.read_text(encoding="utf-8"), BEGIN, END).rstrip() if p.exists() else ""
        if re.search(r"^repos:\s*[\[{]", text, re.M):
            raise DisclosureError(f"{PRE_COMMIT_CONFIG}: `repos:` is written inline; make it a block list "
                                  "and run `ai-disclose init` again")
        lines = text.splitlines() if text else []
        if not any(re.match(r"repos:\s*$", ln) for ln in lines):
            lines += ["repos:"]
        declared = re.search(r"^default_install_hook_types:[^\n]*(?:\n(?:[ \t]+[^\n]*|-[^\n]*))*", text, re.M)
        if declared:
            missing = [h for h in GIT_HOOKS if h not in declared.group(0)]
            if missing:
                raise DisclosureError(f"{PRE_COMMIT_CONFIG}: default_install_hook_types lacks "
                                      f"{', '.join(missing)}, so those hooks would never be installed; "
                                      "add them and run `ai-disclose init` again")
        else:
            lines = [BEGIN, "default_install_hook_types: [pre-commit, commit-msg, post-commit]", END] + lines
        entry = [f"  {BEGIN}", f"  - repo: {REPO_URL}", "    rev: main   # pin to a tag or commit when you can",
                 "    hooks:"] + [f"      - id: ai-disclose-{h}" for h in GIT_HOOKS] + [f"  {END}"]
        start = next(i for i, ln in enumerate(lines) if re.match(r"repos:\s*$", ln)) + 1
        stop = next((i for i in range(start, len(lines)) if re.match(r"[A-Za-z_]", lines[i])), len(lines))
        while stop > start and not lines[stop - 1].strip():   # keep the entry with the list, not the gap
            stop -= 1
        lines[stop:stop] = entry
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return HookSetup(list(GIT_HOOKS), [PRE_COMMIT_CONFIG], "run `pre-commit install` to activate the hooks")

    # ---- fit the project's own tooling
    def detect_languages(self) -> List[str]:
        r = self.root
        marks = {"R": ("DESCRIPTION", "renv.lock", "*.Rproj", "*.R", "*.Rmd"), "Rust": ("Cargo.toml",),
                 "JavaScript/TypeScript": ("package.json", "tsconfig.json"), "Go": ("go.mod",),
                 "Python": ("pyproject.toml", "setup.py", "requirements.txt")}
        return [lang for lang, pats in marks.items() if any(next(r.glob(g), None) for g in pats)]

    def _rbuildignore(self) -> Path:
        low = self.root / ".rbuildignore"
        return low if low.exists() else self.root / ".Rbuildignore"

    def exclude_from_r_build(self) -> List[str]:
        """R packages: `R CMD build` rejects unknown top-level files, so list ours in .Rbuildignore."""
        if not (self.root / "DESCRIPTION").exists():
            return []
        p = self._rbuildignore()
        have = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        missing = [x for x in RBUILDIGNORE if x not in have]
        if not missing:
            return []
        p.write_text("".join(ln + "\n" for ln in have + missing), encoding="utf-8")
        return [p.name]

    def _unexclude_from_r_build(self) -> bool:
        p = self._rbuildignore()
        if not p.exists():
            return False
        have = p.read_text(encoding="utf-8").splitlines()
        kept = [ln for ln in have if ln not in RBUILDIGNORE]
        if len(kept) == len(have):
            return False
        if kept:
            p.write_text("".join(ln + "\n" for ln in kept), encoding="utf-8")
        else:
            p.unlink()
        return True

    # ---- Claude Code hooks
    def _settings(self) -> Path:
        return self.root / ".claude" / "settings.local.json"

    @staticmethod
    def _ours(entry) -> bool:
        return any(any(m in (h.get("command") or "") for m in CLAUDE_MARKS)
                   for h in entry.get("hooks", []))

    def install_agent_hooks(self) -> List[str]:
        p = self._settings()
        p.parent.mkdir(exist_ok=True)
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        hooks = data.setdefault("hooks", {})
        capture = {"hooks": [{"type": "command",
                              "command": f"{_py()} -m ai_disclose capture claude-code"}]}
        guard = {"matcher": GUARD_MATCHER,
                 "hooks": [{"type": "command", "command": f"{_py()} -m ai_disclose guard claude-code"}]}
        for event, entry in (("UserPromptSubmit", capture), ("Stop", capture), ("PreToolUse", guard)):
            hooks[event] = [e for e in hooks.get(event, []) if not self._ours(e)] + [entry]
        p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return [".claude/settings.local.json"]

    def agent_hooks_installed(self) -> bool:
        p = self._settings()
        if not p.exists():
            return False
        data = json.loads(p.read_text(encoding="utf-8"))
        return any(self._ours(e) for e in data.get("hooks", {}).get("Stop", []))

    def _uninstall_agent_hooks(self) -> bool:
        p = self._settings()
        if not p.exists():
            return False
        data = json.loads(p.read_text(encoding="utf-8"))
        changed = False
        for event in list(data.get("hooks", {})):
            kept = [e for e in data["hooks"][event] if not self._ours(e)]
            changed |= len(kept) != len(data["hooks"][event])
            if kept:
                data["hooks"][event] = kept
            else:
                del data["hooks"][event]
        if not data.get("hooks"):
            data.pop("hooks", None)
        if changed:
            if data:
                p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            else:
                p.unlink()
        return changed

    # ---- instruction files for every assistant
    def render_instructions(self, behaviour: str) -> str:
        return agent_instructions.render(behaviour)

    def install_instructions(self, behaviour: str) -> List[str]:
        text = self.render_instructions(behaviour)
        targets = list(ALWAYS) + [f for f in IF_PRESENT if (self.root / f).exists()]
        block = f"{MD_BEGIN}\n{text.rstrip()}\n{MD_END}\n"
        pointer = f"{MD_BEGIN}\nSee @AGENTS.md for how to record AI use in this project.\n{MD_END}\n"
        for rel, content in [(t, block) for t in targets] + [(POINTER, pointer)]:
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            existing = _strip(p.read_text(encoding="utf-8"), MD_BEGIN, MD_END).rstrip() if p.exists() else ""
            if rel == POINTER and "@AGENTS.md" in existing:
                content = ""   # the student already imports it
            p.write_text((existing + "\n\n" if existing and content else existing + "\n" if existing else "")
                         + content, encoding="utf-8")
        return targets + [POINTER]

    def _uninstall_instructions(self) -> int:
        n = 0
        for rel in list(ALWAYS) + [POINTER] + list(IF_PRESENT):
            p = self.root / rel
            if not p.exists() or MD_BEGIN not in p.read_text(encoding="utf-8"):
                continue
            rest = _strip(p.read_text(encoding="utf-8"), MD_BEGIN, MD_END).strip()
            if rest:
                p.write_text(rest + "\n", encoding="utf-8")
            else:
                p.unlink()
            n += 1
        return n

    # ---- all of it
    def uninstall(self) -> str:
        hooks = self._remove_git_hooks() + self._remove_pre_commit()
        agent = self._uninstall_agent_hooks()
        files = self._uninstall_instructions()
        r = self._unexclude_from_r_build()
        return (f"removed {hooks} git hook(s), {'Claude Code hooks, ' if agent else ''}"
                f"instructions from {files} file(s){', .Rbuildignore entries' if r else ''}; "
                "records and history are untouched")
