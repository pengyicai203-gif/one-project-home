# One Project Home

A local file butler for people who use several AI tools. Deterministic
local code does the file chores — filing, indexing, deduplication — with
zero model calls and zero tokens. One project gets exactly one workspace;
every AI tool works inside it instead of creating its own folder tree.
The SQLite index is the single source of truth: tools query it for a few
precise results instead of scanning your disk.

> Chinese is the primary language of this project. This file is the
> basic English translation; `awm help-en` prints key CLI descriptions
> in English. Community translation contributions are welcome.

## Core principles

- **One project, one workspace** under `projects/<project>/`, never split
  by AI tool. Aliases/keywords drive automatic filing.
- **Auto-filing**: downloads are scored deterministically (file name,
  archive contents, text) and filed into the matching project; unsure
  files go to a pending folder instead of being guessed. Every batch
  can be undone.
- **Token-saving index**: `search` returns a few compact results
  (final versions only by default); moves/renames are tracked so old
  paths resolve to the current address (`old-path`).
- **Sensitive vault, layered**: an outer zone (shareable only by
  single-file, single-tool, single-purpose, expiring, one-time grants)
  and an inner zone (never exposed to AI — no names, no paths, counts
  only). Passwords never enter the model context; delivery goes through
  local adapters (tool vault / OS keychain / browser fill / user types
  it) and stops rather than handing a password to the model.
- **Optional local models**: classification/summary/semantic search,
  vision (`vision`) and whisper transcription (`transcribe`) run on
  your own machine (Ollama / LM Studio / llama.cpp / whisper.cpp),
  off by default, degrade gracefully, and never see sensitive files.
- **Learning from corrections**: when you fix a file's project
  (`correct`, or click-assign in the GUI), token/platform rules are
  learned so similar downloads file themselves next time.
- **Download source registration**: the browser extension registers
  where each download came from (URL/platform), so random-named files
  can still be filed correctly (`register-source`, `sources`).

## Quick start (Python 3 standard library, no dependencies)

```bash
python3 awm.py init ~/AI-Workspace
python3 awm.py add-project ~/AI-Workspace --name my-project --alias mp --keywords demo
python3 awm.py ingest ~/AI-Workspace ~/Downloads
python3 awm.py status ~/AI-Workspace
python3 awm.py gui ~/AI-Workspace          # local web UI, 127.0.0.1 only
python3 awm.py help-en                     # key commands in English
```

## More features

- Version lineage (`version`/`history`/`mark-final`), deprecation state
  (`version-state`), metadata diff (`version-compare`)
- Per-file locks for concurrent AI tools, enforced on filing, import,
  versioning, sync, undo and GUI assignment
- First-time import wizard with a visual confirmation page in the GUI
  (exclude / rename / merge per folder, copy by default, undoable)
- AI tool detection and adapters (`tools-detect`/`adapt`), merge with
  backup + confirmation (`adapt-apply`/`adapt-restore`), new-tool
  detection (`detect-new-tools`)
- Login-autostart generators for macOS/Windows (`autostart`) — they
  only generate files, never install anything
- Project type templates + context files (`project-init`,
  `project-context`), lifecycle pause/archive/revive
  (`project-lifecycle`)
- Large/cold file report and cold-archive registration to an external
  drive while staying searchable (`storage-report`, `cold-archive`)
- One-screen audit summary in CLI and GUI (`audit-screen`); the audit
  log never contains contents, field values or secrets
- MCP entry point for AI tools, VS Code/Cursor extension source, and a
  browser extension for password fill + download source registration

## Not done yet / limits

Validated on macOS (core filing, Codex MCP, Chrome extension, VS Code,
local models). Windows, Edge/Firefox, Cursor and the 4B model tier are
not yet validated. Unencrypted vault files rely on permission isolation;
optional AES-256-GCM encryption is available (`vault-encrypt`). closed desktop
tools can only be bridged/collected, not forced to change their
internals. See `ROADMAP.md` for the current status and plans.
