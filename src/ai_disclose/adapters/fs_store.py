"""Records on disk, under .ai-disclosure/. Implements app.ports.Store (its four roles).

.ai-disclosure/
  config.json
  .gitignore                 ignores pending/
  pending/                   chats waiting for the next commit (like changelog.d/)
    <name>.json              one fragment per conversation
    state.json               the commit being built
  records/<rid>/             one per commit that consumed chats (committed)
    record.json
    fragments/<n>.json       this commit's slice of each conversation (turns from..to)
    chat-<n>.md              the same, readable
  files/<path>.json          per-file sidecar: which lines each record influenced
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from ..app.layout import LAYOUT, ROOT as D
from ..domain.errors import DisclosureError
from ..domain.models import (ArchivedFiles, Building, Claim, Config, FileInfluence, FileWrite,
                             Fragment, FragmentRef, LineRange, Message, Record, SidecarEntry, State,
                             Totals)
from .chat_markdown import render_chat

READER_README = """# AI disclosure record

Managed by [ai-disclose](https://pypi.org/project/ai-disclose/).

- `records/<id>/` is one commit's slice of the AI conversations (`chat-N.md`, turns from..to of each
  conversation; a conversation can span many commits) plus `record.json`: tools, references, and
  per-file line ranges the AI influenced.
- `files/<path>.json` is the per-file sidecar: every record that touched that file.
- Every commit message ends with `AI-Assistance: none|used` and, if used, `AI-Record: <id>`.
- `config.json` holds the project's mode (`tutor`: assistants guide and never write code;
  `assist`: assistants may write code, which is disclosed).
- Check it: `ai-disclose verify`. See a file line by line: `ai-disclose blame <file>`.
- Summary for submission: `ai-disclose report`.
"""


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---- codec: domain objects <-> the JSON schema on disk

def _range_to(r: LineRange) -> dict:
    return {"start": r.start, "end": r.end, "level": r.level, "sources": list(r.sources)}


def _range_from(d: dict) -> LineRange:
    return LineRange(d["start"], d["end"], d["level"], tuple(d.get("sources", [])))


def fragment_to_dict(f: Fragment) -> dict:
    return {"id": f.id, "source": f.source, "tool": f.tool, "session": f.session,
            "transcript_path": f.transcript_path, "start_line": f.start_line,
            "end_line": f.end_line, "captured": f.captured,
            "messages": [{"role": m.role, "text": m.text, "ts": m.ts} for m in f.messages],
            "writes": [{"file": w.file, "text": w.text, "tool": w.tool} for w in f.writes],
            "reads": list(f.reads), "urls": list(f.urls),
            "claims": [{"file": d.file, "lines": list(d.lines) if d.lines else None,
                        "level": d.level} for d in f.claims],
            "note": f.note, "conversation": f.conversation, "through_sha": f.through_sha}


def fragment_from_dict(d: dict) -> Fragment:
    return Fragment(
        source=d["source"], tool=d["tool"], session=d.get("session"),
        transcript_path=d.get("transcript_path"), start_line=d.get("start_line", 0),
        end_line=d.get("end_line", 0), captured=d.get("captured", ""),
        messages=[Message(m["role"], m["text"], m.get("ts")) for m in d.get("messages", [])],
        writes=[FileWrite(w["file"], w["text"], w["tool"]) for w in d.get("writes", [])],
        reads=list(d.get("reads", [])), urls=list(d.get("urls", [])),
        claims=[_claim_from(x) for x in d.get("claims", [])],
        note=d.get("note", ""), id=d.get("id", ""), conversation=d.get("conversation", ""),
        through_sha=d.get("through_sha", ""))


def _claim_from(x: dict) -> Claim:
    try:
        return Claim(x["file"], tuple(x["lines"]) if x.get("lines") else None, x["level"])
    except DisclosureError as e:
        raise ValueError(str(e))


def _file_to(f: FileInfluence) -> dict:
    return {"path": f.path, "added_lines": f.added_lines, "ai_lines": dict(f.ai_lines),
            "ranges": [_range_to(r) for r in f.ranges], "touched_only": f.touched_only}


def _file_from(d: dict) -> FileInfluence:
    return FileInfluence(d["path"], d["added_lines"], d["ai_lines"],
                         tuple(_range_from(r) for r in d["ranges"]), d["touched_only"])


def record_to_dict(r: Record) -> dict:
    return {"version": 2, "id": r.id, "created": r.created, "base": r.base, "mode": r.mode,
            "tools": list(r.tools), "references": {"urls": list(r.urls), "files_read": list(r.files_read)},
            "fragments": [dataclasses.asdict(f) for f in r.fragments],
            "files": [_file_to(f) for f in r.files],
            "totals": dataclasses.asdict(r.totals), "redactions": r.redactions}


def record_from_dict(d: dict) -> Record:
    return Record(
        id=d["id"], created=d["created"], base=d.get("base"), tools=list(d["tools"]),
        urls=list(d["references"]["urls"]), files_read=list(d["references"]["files_read"]),
        fragments=[FragmentRef(**f) for f in d["fragments"]],
        files=[_file_from(f) for f in d["files"]], totals=Totals(**d["totals"]),
        redactions=d.get("redactions", 0), mode=d["mode"])


def _entry_to(e: SidecarEntry) -> dict:
    return {"record": e.record, "added_lines": e.added_lines, "ai_lines": dict(e.ai_lines),
            "ranges": [_range_to(r) for r in e.ranges], "touched_only": e.touched_only}


def _entry_from(d: dict) -> SidecarEntry:
    return SidecarEntry(d["record"], d["added_lines"], d["ai_lines"],
                        tuple(_range_from(r) for r in d["ranges"]), d["touched_only"])


class FsStore:
    def __init__(self, root: Path):
        self.root = root
        self.base = root / D

    def project_name(self) -> str:
        return self.root.name

    def _rel(self, p: Path) -> str:
        return str(p.relative_to(self.root))

    # ---- config & state
    def is_set_up(self) -> bool:
        return (self.base / "config.json").exists()

    def initialize(self, config: Config) -> List[str]:
        (self.base / "pending").mkdir(parents=True, exist_ok=True)
        (self.base / ".gitignore").write_text("pending/\n", encoding="utf-8")
        (self.base / "README.md").write_text(READER_README, encoding="utf-8")
        return [self.save_config(config), f"{D}/.gitignore", f"{D}/README.md"]

    def load_config(self) -> Config:
        p = self.base / "config.json"
        if not p.exists():
            raise DisclosureError("ai-disclose is not set up here; run `ai-disclose init`")
        d = json.loads(p.read_text(encoding="utf-8"))
        return Config(d.get("since"), d.get("created", ""), d.get("mode", "tutor"), d.get("version", 2))

    def save_config(self, config: Config) -> str:
        self.base.mkdir(exist_ok=True)
        p = self.base / "config.json"
        p.write_text(_dump({"version": config.version, "since": config.since,
                            "created": config.created, "mode": config.mode}), encoding="utf-8")
        return self._rel(p)

    def load_state(self) -> State:
        p = self.base / "pending" / "state.json"
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                b = d.get("building")
                return State(Building(b["rid"], tuple(b["fragments"])) if b else None)
            except (ValueError, KeyError):
                pass
        return State()

    def save_state(self, state: State) -> None:
        (self.base / "pending").mkdir(parents=True, exist_ok=True)
        b = state.building
        (self.base / "pending" / "state.json").write_text(_dump({
            "building": {"rid": b.rid, "fragments": list(b.fragments)} if b else None,
        }), encoding="utf-8")

    # ---- pending fragments
    def list_pending(self) -> List[Tuple[str, Fragment]]:
        d = self.base / "pending"
        out = []
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.name == "state.json":
                    continue
                try:
                    out.append((p.name, fragment_from_dict(json.loads(p.read_text(encoding="utf-8")))))
                except (ValueError, KeyError):
                    raise DisclosureError(f"unreadable pending fragment: {p}")
        return out

    def write_pending(self, name: str, frag: Fragment) -> None:
        (self.base / "pending").mkdir(parents=True, exist_ok=True)
        (self.base / "pending" / name).write_text(_dump(fragment_to_dict(frag)), encoding="utf-8")

    def remove_pending(self, name: str) -> None:
        p = self.base / "pending" / name
        if p.exists():
            p.unlink()

    # ---- records
    def record_ids(self) -> List[str]:
        d = self.base / "records"
        return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []

    def record_exists(self, rid: str) -> bool:
        return (self.base / "records" / rid / "record.json").exists()

    def read_record(self, rid: str) -> Record:
        p = self.base / "records" / rid / "record.json"
        if not p.exists():
            raise DisclosureError(f"no record {rid}")
        try:
            return record_from_dict(json.loads(p.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError):
            raise DisclosureError(f"record {rid}: record.json is unreadable")

    def archive_slice(self, rid: str, index: int, frag: Fragment, ref: FragmentRef) -> ArchivedFiles:
        rdir = self.base / "records" / rid
        (rdir / "fragments").mkdir(parents=True, exist_ok=True)
        a = ArchivedFiles(f"fragments/{index}.json", f"chat-{index}.md",
                          _dump(fragment_to_dict(frag)), render_chat(frag, index, ref))
        (rdir / a.file).write_text(a.fragment_text, encoding="utf-8")
        (rdir / a.chat).write_text(a.chat_text, encoding="utf-8")
        return a

    def read_archived(self, rid: str, ref: FragmentRef) -> Optional[ArchivedFiles]:
        rdir = self.base / "records" / rid
        f, c = rdir / ref.file, rdir / ref.chat
        if not (ref.file and ref.chat and f.is_file() and c.is_file()):
            return None
        return ArchivedFiles(ref.file, ref.chat, f.read_text(encoding="utf-8"),
                             c.read_text(encoding="utf-8"))

    def write_record(self, record: Record) -> None:
        rdir = self.base / "records" / record.id
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "record.json").write_text(_dump(record_to_dict(record)), encoding="utf-8")

    def delete_record(self, rid: str) -> None:
        shutil.rmtree(self.base / "records" / rid, ignore_errors=True)

    # ---- sidecars
    def _sc(self, path: str) -> Path:
        return self.root / LAYOUT.sidecar_file(path)

    def sidecar_paths(self) -> List[str]:
        d = self.base / "files"
        if not d.is_dir():
            return []
        return sorted(json.loads(p.read_text(encoding="utf-8"))["path"] for p in d.rglob("*.json"))

    def load_sidecar(self, path: str) -> List[SidecarEntry]:
        p = self._sc(path)
        if not p.exists():
            return []
        return [_entry_from(e) for e in json.loads(p.read_text(encoding="utf-8"))["entries"]]

    def save_sidecar(self, path: str, entries: Sequence[SidecarEntry]) -> None:
        p = self._sc(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_dump({"path": path, "entries": [_entry_to(e) for e in entries]}), encoding="utf-8")

    def delete_sidecar(self, path: str) -> None:
        p = self._sc(path)
        if p.exists():
            p.unlink()
