# ai-disclose

A per-commit record of how AI was used in your git project, built to be believed by someone who doubts it. Two things do the work:

- **[git-ai](https://usegitai.com)** records, as an agent writes, which lines it wrote (in git notes). It does not guess from text similarity, so it does not mislabel your own idiomatic code.
- **ai-disclose** archives the conversations behind each commit, tells every assistant how to behave (tutor mode), and cross-checks the two: AI lines under a "no AI" declaration, or in a project that said assistants must only teach, fail `verify`.

It works like towncrier: new chat turns accumulate in a pending buffer, and each commit **consumes** what is pending into its own archived record, then clears the buffer. A conversation is not tied to one commit: it can span many, and each commit archives the next slice of it.

## Install and inject

```bash
uv tool install git+https://github.com/112345brian/ai-disclosure   # once per machine (Windows, macOS, Linux)
cd my-project                  # any git repo, any language
ai-disclose init               # tutor mode by default; --mode assist allows AI-written code
```

`init` looks at the project (R, Rust, JavaScript/TypeScript, Go, Python, or several) and adjusts: for an R package it lists our files in `.Rbuildignore` so `R CMD build` accepts them. Nothing is added to the project's own build or dependencies. Prefer the towncrier way? `uv add --dev git+https://github.com/112345brian/ai-disclosure` then `uv run ai-disclose init` works too (run `uv init --bare` first in a non-Python project).

For line-level attribution install [git-ai](https://usegitai.com) once per machine; `init` and `status` say whether it is on.

**pre-commit.** If the project has a `.pre-commit-config.yaml` (or you pass `--pre-commit`), `init` declares the three hooks there instead of writing `.git/hooks`. Commit the file; every clone then gets the hooks with a plain `pre-commit install`. The hooks are defined in this repo's `.pre-commit-hooks.yaml`; pin `rev:` to a tag or commit.

`init` injects itself:

- **git hooks** `pre-commit`, `commit-msg`, `post-commit` (wrapped around any hooks you already have)
- **instructions for every assistant**: the full block in `AGENTS.md` (created if missing; it works across tools), and a one-line `@AGENTS.md` import in `CLAUDE.md`, plus `GEMINI.md`, `.github/copilot-instructions.md` or `.cursorrules` if they exist. Your own text is untouched. These files are committed, so the instructions follow every clone.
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

ai-disclose never calls a model or a service, so there is nothing to configure. (git-ai has its own optional cloud product; you do not need it, and ai-disclose only reads the notes git-ai writes into your repo.) The assistant already in your project records itself: the injected instructions teach it the `ai-disclose log` command, and Claude Code sessions are additionally captured from their transcripts by hooks. A test fails if our code ever imports a network module or reads an API key.

```bash
# what an assistant runs after helping (calls in one session are merged)
ai-disclose log --tool "Codex" --user "how do I loop?" --assistant "explained for-loops" \
  --wrote src/a.py --read notes.md --url https://docs.python.org/3/
ai-disclose status   # "automatic capture: on" when Claude Code hooks make this unnecessary
```

## The cycle

1. **Capture.** Claude Code chats are captured automatically, including the files it wrote, the files it read, and the URLs it cited. For any other tool, save the chat: `ai-disclose add --tool ChatGPT chat.txt` (or `-` for stdin). With no chat to save, declare use with a note: `ai-disclose add --tool Copilot --note "autocomplete suggested the loop in a.R"`.
2. **Commit.** `pre-commit` writes `records/<id>/`: this commit's slice of each conversation (turns *from..to*, readable `chat-N.md`), references, and the files the transcript says the AI wrote, staged into the same commit. The message gets `AI-Assistance: used` and `AI-Record: <id>`, or `AI-Assistance: none`. git-ai attaches its line-level note to the same commit.
3. **Clear.** After the commit succeeds, `post-commit` deletes the archived tail from the buffer; the conversation itself carries on and its next turns go to the next commit. An aborted commit loses nothing.

**Where a conversation left off is read from the committed records**, not from local state, so a fresh clone or a deleted `pending/` cannot archive old turns twice. Conversation ids: the Claude Code session, the `--session` of `log`, or for pasted chats a name derived from the chat. Paste a longer copy of the same chat later, or pass `--conversation NAME`, and only the new turns are archived; a paste that contradicts what is archived is refused.

## Seeing the influence

```bash
git ai blame src/a.R           # per line: which agent session wrote it (git-ai)
git ai stats --json            # AI vs human lines for a commit
ai-disclose status             # pending chats, and whether git-ai is recording
ai-disclose report -o AI_DISCLOSURE.md
ai-disclose verify             # exit 1 if anything doesn't add up
```

`verify` fails when:
- an archived record was edited or deleted (checked against git history), or no longer matches its hash;
- a commit has no declaration (`--no-verify`), or a conversation's slices are not contiguous;
- **git-ai attributes lines to an AI under `AI-Assistance: none`, or in tutor mode.**

It warns when the transcript shows the AI wrote a file that git-ai has no AI attribution for (a missed checkpoint, git-ai not running, or you rewrote it by hand), and when a commit declaring no AI use repeats code from a chat you pasted in earlier. `verify` and `report` read git-ai's notes straight from git (`refs/notes/ai`), so a reader can run them without installing git-ai.

### Chats from ChatGPT and other tools

git-ai only sees agents that write files, so code you copy out of a browser chat needs another route. Save the chat (`ai-disclose add --tool ChatGPT chat.txt`; ChatGPT's own copy-paste, `You:`/`ChatGPT:` and markdown `# User`/`# Assistant` formats all work). The report then lists any **run of 3 or more consecutive committed lines that repeat a code block from the AI's reply**, ignoring whitespace. It is deliberately strict: one shared line, or a few `library(dplyr)`-style lines, prove nothing and are not reported, and it never calls a match proof of copying. Code you retyped or reworded is not found. Claude Code chats are left out of this check because git-ai attributes those at write time.

## Why it protects you

- Chats are archived at the moment of the commit, not reconstructed later.
- Attribution is recorded when the agent writes, not inferred afterwards, so it cannot accuse you of lines you wrote yourself.
- The two records are independent (git-ai's notes, our chat archive) and `verify` checks that they agree.
- The report shows the other side too: lines git-ai has no entry for are untracked, and it says which commits have notes at all.
- Secrets (API keys, private keys) are redacted before a chat is archived.
- To make the record hard to dismiss as made after the fact: push often to a remote you do not control, sign your commits, and push git-ai's notes (`git push origin refs/notes/ai`). The server's push times are evidence this tool cannot create on its own.

## Architecture

Dependencies point inward; `tests/test_architecture.py` fails if they don't.

```
src/ai_disclose/
  domain/     entities and policy, stdlib only, no I/O
              models (Fragment, Record...), authorship (reads git-ai's notes, cross-checks them),
              declaration (trailers), modes (behaviour policy), integrity, seal (hash rule),
              redaction (policy), conversations, records, identity
  app/        use cases + the ports they need (ports.py, role-split) + layout (paths)
              consume (pre-commit / apply-stamp / post-commit), capture (hook, add, log),
              verify, report, inspection, setup (init, mode), guard
  adapters/   git_vcs, fs_store, claude_code, injector (hooks + CLAUDE.md/AGENTS.md),
              agent_instructions (the `log` protocol text), secrets, workspace,
              pasted_chat, chat_markdown, markdown_report, clock
  cli.py      controllers (parse, call a use case, print)
  wiring.py   composition root: the only place that picks adapters
```

Ports exist where there is real volatility: the VCS, where records live, which agents can be captured, how the tool is injected, the clock. Line attribution is not ours: it is git-ai's. Adding another agent (Codex, Cursor) means one new `TranscriptReader` adapter and a line in `wiring.py`.

## Limits, stated plainly

- It records what was captured or declared. AI use you never saved, captured or declared is invisible to it. Code pasted from a browser chat is invisible to git-ai; it is found only if you saved the chat, and only when 3 or more consecutive lines repeat it.
- git-ai attributes the lines an agent wrote. Lines it has no entry for are *untracked*, not proven human. Its `h_` human attribution is not proof you typed a line either: git-ai also credits your uncommitted changes to a human when it checkpoints before an agent edits (this tool's report therefore never says a person typed anything). Only its IDE extension (VS Code, Cursor, Windsurf) observes typing, and RStudio has none.
- A missed checkpoint can label AI-written lines as human. That is what the transcript cross-check warning is for; it is a warning because rewriting a file by hand is legitimate.
- Tutor mode is a request to assistants plus one hard check (Claude Code's edit tools). Edits made through a shell command or another tool are not blocked, but git-ai attributes Bash-created files too, and `verify` fails any AI lines in tutor mode.
- The record is local and can be rewritten before you publish it. Its force comes from pushes, signed commits and timestamps outside your machine, which you have to provide.
- Archived chats go into repo history. Keep private information out of chats you intend to share; the redactor only knows vendor-style secrets.
- Only commits after `init` are covered; the report says how many earlier ones are not.
- Git hooks live in `.git/hooks` and are not cloned; run `ai-disclose init` in each clone. git-ai is installed per machine, and its notes are not pushed unless you push `refs/notes/ai`.
- Check your course's AI policy; this records disclosure, it doesn't make any use permitted.

## Develop

Managed with [uv](https://docs.astral.sh/uv/) (`uv_build` backend, `uv.lock` committed):

```bash
uv sync
uv run pytest            # ~30s: the tests run in parallel (pytest-xdist), each in its own temp repo
uv run ruff check .
uv build
```

`uv run python -m unittest discover -s tests` also works, but runs serially and takes minutes: every integration test makes real git commits and runs real git hooks.
