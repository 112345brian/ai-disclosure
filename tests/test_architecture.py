"""The Dependency Rule as failing tests: source dependencies point inward.

An allow-list, not a block-list: each layer may import only what is named here.

  domain    stdlib (minus I/O modules) + domain
  app       stdlib (minus I/O modules) + domain + app
  adapters  stdlib + domain + app + adapters
  cli, wiring  anything of ours (the outermost ring)
"""
import ast
import re
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "src" / "ai_disclose"
NAME = "ai_disclose"
IO_MODULES = {"subprocess", "shutil", "os", "pathlib", "socket", "sys", "tempfile", "urllib", "http",
              "datetime", "time", "io", "glob"}
# Third-party code is allowed only where a library does a job we should not hand-roll, and only there.
THIRD_PARTY = {"adapters/secrets.py": {"detect_secrets"}}
INNER = {"domain": {"domain"}, "app": {"domain", "app"}, "adapters": {"domain", "app", "adapters"}}
NO_IO = {"domain", "app"}


def imports_of(path: Path, root: Path, name: str = NAME):
    """Yield (top-level target, is_ours) for every import in a file, relative ones resolved."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    pkg = list(path.relative_to(root).with_suffix("").parts[:-1])
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")
                yield (top[1] if top[0] == name and len(top) > 1 else top[0]), top[0] == name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[:len(pkg) - (node.level - 1)]
                parts = base + (node.module.split(".") if node.module else [])
                if not parts:  # `from .. import x`: x is the layer
                    parts = [node.names[0].name]
                yield parts[0], True
            else:
                mod = (node.module or "").split(".")
                yield (mod[1] if mod[0] == name and len(mod) > 1 else mod[0]), mod[0] == name


def violations(root: Path, layer: str, name: str = NAME):
    bad = []
    for f in sorted(p for p in (root / layer).rglob("*.py") if p.name != "__init__.py"):
        for target, ours in imports_of(f, root, name):
            where = f"{f.relative_to(root)} imports {target}"
            if ours:
                if target not in INNER[layer]:
                    bad.append(where + " (not allowed in this layer)")
            elif target not in sys.stdlib_module_names:
                if target not in THIRD_PARTY.get(f.relative_to(root).as_posix(), ()):
                    bad.append(where + " (third-party)")
            elif layer in NO_IO and target in IO_MODULES:
                bad.append(where + " (I/O in an inner layer)")
    return bad


class DependencyRule(unittest.TestCase):
    def test_domain_is_pure(self):
        self.assertEqual(violations(PKG, "domain"), [])

    def test_use_cases_depend_only_inward(self):
        self.assertEqual(violations(PKG, "app"), [])

    def test_adapters_do_not_reach_into_controllers(self):
        self.assertEqual(violations(PKG, "adapters"), [])

    def test_there_are_files_to_check(self):
        for layer in INNER:
            self.assertTrue(list((PKG / layer).glob("*.py")), layer)

    def test_no_network_and_no_api_keys_anywhere(self):
        """The tool is local-only: it must never import a network module or read credentials."""
        net = {"socket", "ssl", "http", "urllib", "requests", "httpx", "aiohttp", "anthropic",
               "openai", "ftplib", "smtplib", "xmlrpc"}
        bad = []
        for f in sorted(PKG.rglob("*.py")):
            text = f.read_text(encoding="utf-8")
            for target, _ in imports_of(f, PKG):
                if target in net:
                    bad.append(f"{f.relative_to(PKG)} imports {target}")
            for needle in ("os.environ", "getenv", "environ["):  # code that reads credentials
                if needle in text:
                    bad.append(f"{f.relative_to(PKG)} mentions {needle}")
        self.assertEqual(bad, [])

    def test_the_scan_catches_violations(self):
        """Probe a throwaway package, never the real tree."""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / NAME
            (root / "domain").mkdir(parents=True)
            (root / "domain" / "probe.py").write_text(
                "import subprocess\nimport requests\nfrom ..adapters import git_vcs\n"
                "from ai_disclose.app import ports\n")
            found = violations(root, "domain")
        self.assertEqual(len(found), 4, found)


class SingleImplementations(unittest.TestCase):
    """One sanctioned implementation per capability: no shadow entry points."""

    def sources(self):
        return {f.relative_to(PKG).as_posix(): f.read_text(encoding="utf-8")
                for f in PKG.rglob("*.py")}

    def users(self, needle):
        return sorted(n for n, t in self.sources().items() if re.search(needle, t))

    def test_only_the_git_adapter_runs_subprocesses(self):
        self.assertEqual(self.users(r"\bsubprocess\b"), ["adapters/git_vcs.py"])

    def test_the_clock_is_built_only_in_the_composition_root(self):
        self.assertEqual(self.users(r"SystemClock\("), ["wiring.py"])
        self.assertEqual(self.users(r"\.now\(\)").count("domain"), 0)
        self.assertEqual(self.users(r"datetime\.now|datetime\.datetime\.now"), ["adapters/clock.py"])

    def test_nothing_else_shells_out_to_git(self):
        self.assertEqual(self.users(r"\brun_git\("), [])
        self.assertEqual(self.users(r"\[\"git\""), ["adapters/git_vcs.py"])

    def test_secret_detection_lives_only_in_the_secrets_adapter(self):
        self.assertEqual(self.users(r"detect_secrets"), ["adapters/secrets.py"])
        self.assertEqual(self.users(r"PRIVATE KEY"), ["adapters/secrets.py"])


class ResultsAreNotDiscarded(unittest.TestCase):
    """Checks that report problems only help if the caller uses what they return."""
    CHECKS = ("check_seal", "check_authorship", "check_pasted", "check_declarations", "check_ownership",
              "check_continuity", "check_modes", "decide_stamp", "parse_note")

    def test_no_caller_throws_a_check_result_away(self):
        bad = []
        for f in sorted(PKG.rglob("*.py")):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                        and getattr(node.value.func, "id", getattr(node.value.func, "attr", "")) in self.CHECKS):
                    bad.append(f"{f.relative_to(PKG)}:{node.lineno}")
        self.assertEqual(bad, [])


class Instructions(unittest.TestCase):
    def test_every_flag_the_instructions_teach_is_a_real_flag(self):
        from ai_disclose.adapters.agent_instructions import PROTOCOL
        from ai_disclose.cli import build_parser
        sub = next(a for a in build_parser()._actions if getattr(a, "choices", None)).choices["log"]
        known = {o for a in sub._actions for o in a.option_strings}
        taught = set(re.findall(r"(?<![\w-])--[a-z-]+", PROTOCOL)) - {"--no-verify"}  # a git flag
        self.assertTrue(taught)
        self.assertEqual(taught - known, set())


if __name__ == "__main__":
    unittest.main()
