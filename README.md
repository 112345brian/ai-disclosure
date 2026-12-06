# ai-disclose

A per-commit, per-file record of how AI influenced your git project, plus instructions that make every chatbot behave. It works like towncrier: new chat turns accumulate in a pending buffer, and each commit **consumes** what is pending into its own archived record, then clears the buffer. A conversation is not tied to one commit: it can span many, and each commit archives the next slice of it (turns 1-4 in one commit, 5-9 in the next). A commit can hold slices of several conversations. Every file carries a sidecar saying which lines the AI touched.

## Install and inject

```bash
uv tool install ai-disclose    # or, from a checkout: uv tool install .
cd my-project                  # a git repo
ai-disclose init               # tutor mode by default; use --mode assist to allow AI-written code
```

`init` injects itself:

- **git hooks** `pre-commit`, `commit-msg`, `post-commit` (wrapped around any hooks you already have)
- **instructions for every assistant**: a managed block in `CLAUDE.md` and `AGENTS.md` (created if missing), plus `GEMINI.md`, `.github/copilot-instructions.md` or `.cursorrules` if they exist. Your own text is untouched. These files are committed, so the instructions follow every clone.
- **Claude Code hooks** in `.claude/settings.local.json`: conversation capture and the tutor-mode guard (skip with `--no-claude`)
- `.ai-disclosure/` with config and a README for readers

For a chatbot with no project files (ChatGPT in a browser), run `ai-disclose instructions` and paste the output into its custom instructions.

## Modes

| Mode | What assistants are told | Enforcement |
|---|---|---|
| `tutor` (default) | Guide, explain, hint, review. **Never write or edit the student's code**, in files or in chat | Claude Code's file-edit tools are blocked by a `PreToolUse` hook; `verify` flags any record where AI wrote files in tutor mode |
| `assist` | May write code; keep changes small and explained; everything is disclosed | Disclosure only |

`ai-disclose mode` shows it; `ai-disclose mode assist` changes it and rewrites the instructions. The mode is stored in `.ai-disclosure/config.json` (committed, so changes show in history) and stamped into each record.

## No API keys, no network

ai-disclose never calls a model or a service, so there is nothing to configure. The assistant already in your project records itself: the injected instructions teach it the `ai-disclose log` command, and Claude Code sessions are additionally captured from their transcripts by hooks. Everything is local files plus git. A test fails if the code ever imports a network module or reads an API key.

```bash
# what an assistant runs after helping (calls in one session are merged)
ai-disclose log --tool "Codex" --user "how do I loop?" --assistant "explained for-loops" \
  --wrote src/a.py:10-20 --read notes.md --url https://docs.python.org/3/
ai-disclose status   # prints "automatic capture: on" when Claude Code hooks make this unnecessary
```

`--wrote` reads those lines from the file at log time, so they are matched line by line against the commit.

## The cycle

1. **Capture.** Claude Code chats are captured automatically, including the code it wrote into files, the files it read, and the URLs it cited. For any other tool, save the chat: `ai-disclose add --tool ChatGPT chat.txt` (or `-` for stdin). You can also declare influence with no chat: `ai-disclose add --tool Copilot --file src/a.py:10-20 --level adapted`.
2. **Commit.** `pre-commit` compares what is pending with the lines this commit adds and writes `records/<id>/`: this commit's slice of each conversation (turns *from..to*, readable `chat-N.md`), references and line ranges, staged into the same commit. The message gets `AI-Assistance: used` and `AI-Record: <id>`, or `AI-Assistance: none`.
3. **Clear.** After the commit succeeds, `post-commit` deletes the archived tail from the buffer; the conversation itself carries on and its next turns go to the next commit. An aborted commit loses nothing.

**Where a conversation left off is read from the committed records**, not from local state, so a fresh clone or a deleted `pending/` cannot archive old turns twice. Conversation ids: the Claude Code session, the `--session` of `log`, or for pasted chats a name derived from the chat. Paste a longer copy of the same chat later, or pass `--conversation NAME`, and only the new turns are archived; a paste that contradicts what is archived is refused. `verify` checks each conversation's slices are contiguous across commits, and `report` lists every conversation with the commits that hold it.

## Seeing the influence

```bash
ai-disclose status             # pending chats + preview of what the next commit will attribute
ai-disclose blame src/a.py     # per line: V verbatim / A adapted / I idea-level / blank = no AI evidence
ai-disclose report -o AI_DISCLOSURE.md
ai-disclose verify             # exit 1 if anything doesn't add up
```

`.ai-disclosure/files/<path>.json` is each file's sidecar. `blame` maps those ranges onto the current file through `git blame`, so attribution follows lines through later edits.

How lines are matched: **verbatim** if an added line equals (ignoring whitespace) a line the AI wrote into a file or put in a code block; **adapted** if it is at least 85% similar; plus whatever you **claimed** (`add --file`). Short and punctuation-only lines are not evidence by themselves.

## Why it protects you

- Chats are archived at the moment of the commit, not reconstructed later.
- `verify` fails if an archived record is edited or deleted (checked against git history), if a sidecar doesn't match its records, or if a commit has no declaration (`--no-verify`).
- The report shows the other side too: most of your lines have **no** AI evidence, and it says exactly which ones do.
- Secrets (API keys, private keys) are redacted before a chat is archived.

## Architecture

Dependencies point inward; `tests/test_architecture.py` fails if they don't.

```
src/ai_disclose/
  domain/     entities and policy, stdlib only, no I/O
              models (Claim, Fragment, Record...), attribution, declaration (trailers), modes
              (behaviour policy), integrity, seal (hash rule), redaction (policy), filespec,
              conversations, records/sidecars, blame, identity
  app/        use cases + the ports they need (ports.py, role-split) + layout (paths)
              consume (pre-commit / apply-stamp / post-commit), capture (hook, add, log),
              verify, report, inspection, setup (init, mode), guard
  adapters/   git_vcs, fs_store, claude_code, injector (hooks + CLAUDE.md/AGENTS.md),
              agent_instructions (the `log` protocol text), secrets, workspace,
              pasted_chat, chat_markdown, markdown_report, clock
  cli.py      controllers (parse, call a use case, print)
  wiring.py   composition root: the only place that picks adapters
```

Ports exist where there is real volatility: the VCS, where records live, which agents can be captured, how the tool is injected, the clock. Adding another agent (Codex, Cursor) means one new `TranscriptReader` adapter and a line in `wiring.py`.

## Limits, stated plainly

- It records what was captured or declared. AI use you never saved, captured or declared is invisible to it.
- Tutor mode is a request to assistants plus one hard check (Claude Code's edit tools). Instructions can be ignored; edits made through a shell command or another tool are not blocked. Verification catches AI file writes it *captured*, so an uncaptured assistant still depends on honesty. Claude Code's guard lives in a local settings file that a student can remove.
- Matching finds text that survives from the AI's output. A line you retyped in your own words from a chat won't match unless it's similar or declared.
- Archived chats go into repo history. Keep private information out of chats you intend to share.
- Only commits after `init` are covered; the report says how many earlier ones are not.
- Git hooks live in `.git/hooks` and are not cloned; run `ai-disclose init` in each clone.
- Check your course's AI policy; this records disclosure, it doesn't make any use permitted.

## Develop

Managed with [uv](https://docs.astral.sh/uv/) (`uv_build` backend, `uv.lock` committed):

```bash
uv sync
uv run python -m unittest discover -s tests
uv build
```
