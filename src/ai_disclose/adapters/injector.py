"""Putting ai-disclose into a project. Implements app.ports.Injector.

  git hooks            pre-commit, commit-msg, post-commit      (local, not cloned)
  Claude Code hooks    capture + tutor-mode guard               (.claude/settings.local.json)
  agent instructions   a managed block in CLAUDE.md, AGENTS.md, (committed, travels with clones)
                       GEMINI.md, .github/copilot-instructions.md
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import List

from .claude_code import GUARD_MATCHER
from . import agent_instructions

BEGIN = "# >>> ai-disclose >>>"
END = "# <<< ai-disclose <<<"
MD_BEGIN = "<!-- >>> ai-disclose >>> -->"
MD_END = "<!-- <<< ai-disclose <<< -->"
GIT_HOOKS = ("pre-commit", "commit-msg", "post-commit")
CLAUDE_MARKS = ("ai_disclose capture", "ai_disclose guard")
ALWAYS = ("CLAUDE.md", "AGENTS.md")
IF_PRESENT = ("GEMINI.md", ".github/copilot-instructions.md", ".cursorrules")


def _py() -> str:
    return shlex.quote(sys.executable)


def _strip(text: str, begin: str, end: str) -> str:
    return re.sub(re.escape(begin) + r".*?" + re.escape(end) + r"\n*", "", text, flags=re.S)


class ProjectInjector:
    def __init__(self, root: Path, hooks_dir: Path):
        self.root = root
        self.hooks_dir = hooks_dir

    # ---- git hooks
    def install_git_hooks(self) -> List[str]:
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
        return list(GIT_HOOKS)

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
        for rel in targets:
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            existing = _strip(p.read_text(encoding="utf-8"), MD_BEGIN, MD_END).rstrip() if p.exists() else ""
            p.write_text((existing + "\n\n" if existing else "") + block, encoding="utf-8")
        return targets

    def _uninstall_instructions(self) -> int:
        n = 0
        for rel in list(ALWAYS) + list(IF_PRESENT):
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
        d, hooks = self.hooks_dir, 0
        for name in GIT_HOOKS:
            p = d / name
            if p.exists() and BEGIN in p.read_text(encoding="utf-8"):
                rest = _strip(p.read_text(encoding="utf-8"), BEGIN, END)
                if rest.strip() in ("", "#!/bin/sh"):
                    p.unlink()
                else:
                    p.write_text(rest, encoding="utf-8")
                hooks += 1
        agent = self._uninstall_agent_hooks()
        files = self._uninstall_instructions()
        return (f"removed {hooks} git hook(s), {'Claude Code hooks, ' if agent else ''}"
                f"instructions from {files} file(s); records and history are untouched")
