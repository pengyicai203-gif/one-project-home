# One Project Home

[中文](README.md) · **English**

**Your AI tools. One home.**

AI tools change fast. Your projects, knowledge, and data should not have to
move every time you switch.

One Project Home is a local, neutral foundation for the AI tools you already
use. It connects tools from different ecosystems — AI assistants, knowledge
bases, MCP servers, and skills — on your own computer, so they share one
workspace, one memory, and one set of boundaries you control.

Tools are tenants. Your project is the home.

Developed by Hangzhou Jinglin Yiyue Co., Ltd. Open source under Apache-2.0.

## Core principles

1. **The unified workspace is organized by project, not by AI tool.** A
   project always has exactly one project workspace. No matter which AI tool
   created it first, every other tool reads and writes files in that same
   workspace.
2. **Chores cost zero model calls.** Watching, filing, indexing,
   deduplication and path bookkeeping are all done by deterministic local
   code. Your model budget goes to real development and creative work.
3. **Humans can read it.** Plain folders, plain file names. Open it in
   Finder/Explorer and it makes sense without the software.
4. **The index is the single source of truth.** When a file moves or is
   renamed, the index tracks its current path. AI tools query the index and
   go straight to the file instead of burning tokens re-scanning your disk.
5. **Queries are token-frugal.** Search by project, type or keyword and get
   back a handful of compact results — never the whole index dumped into the
   model context.
6. **Filing is fully automatic.** Downloads and cloud artifacts are matched
   to a project and filed away automatically. Anything ambiguous lands in a
   "pending" folder instead of being guessed, and every move can be undone.

## Directory layout

Folder names are created in Chinese (the primary UI language); the structure
is:

```
AI-Workspace/                 ← unified workspace root
  projects/
    my-project/               ← the one and only workspace for this project
      素材/ 制作文件/ 成品/ 文档/ 下载归档/ 归档/
    another-project/
  待归类/                      ← pending: ownership unclear
  软件安装包/                  ← installers (dmg/pkg/exe/msi…), reported, never auto-deleted
  重复文件/                    ← duplicate copies (one copy kept in the project)
  敏感工作区/                  ← sensitive vault (layered), mode 700, AI must not enter
    外区/                      ← outer zone: shareable only via user grants
    内区/                      ← inner zone: not exposed via commands/MCP, no names/paths returned (see boundary below)
  shared/                     ← assets shared across projects
  AGENTS.md                   ← rules for AI tools: stay out of the vault
  .ai-workspace-rules.json    ← same rules, machine-readable
  .index/index.db             ← SQLite index (id/path/project/source/type/version/status/hash)
```

## 30-second demo

```bash
mkdir -p /tmp/awm-demo/dl
./awm init /tmp/awm-demo/ws
./awm add-project /tmp/awm-demo/ws --name demo-project --alias demo --keywords demo
echo demo > "/tmp/awm-demo/dl/demo-notes.md"
echo secret > "/tmp/awm-demo/dl/backup-codes.txt"   # sensitive name → inner zone
./awm ingest /tmp/awm-demo/ws /tmp/awm-demo/dl       # auto-file everything, undoable
./awm search /tmp/awm-demo/ws --keyword demo          # few results; sensitive = counts only
./awm changes /tmp/awm-demo/ws --since 0             # incremental changes, keep next_since
./awm archive-list /tmp/awm-demo/ws <archive-file>   # list archive contents, no extraction
python3 plugins/vscode/package-vsix.py               # package the VS Code/Cursor extension
```

What to notice: files land in their project, AI cannot see sensitive file
names or paths, index queries return a few lines instead of scanning the
disk, and changes are incremental — all local, zero model tokens.

## Set up with your AI in one prompt

After downloading and extracting, copy the full prompt in
[docs/setup-with-ai.md](docs/setup-with-ai.md) to your AI (Codex, Claude
Code, Cursor, ...). It inventories your old projects and installed tools
read-only, shows you a plan for confirmation, then creates the unified
workspace with one workspace per project and connects each tool. Moving real
projects or changing real configs always waits for your confirmation; closed
tools can only be bridged or watched, never promised a default-path change.

## Usage (Python 3.9+ standard library, no dependencies)

The entry point is `awm`: run `./awm <command>` from the repo (executable
script, no install needed), or `pip install .` to get the `awm` command via
`pyproject.toml`. `python3 awm.py <command>` works too. `awm --help` prints
grouped help (currently in Chinese; `awm help-en` covers key commands in
English), and `awm <command> --help` shows per-command options. Errors come
with a plain-language explanation and a suggested next step.

```bash
./awm init ~/AI-Workspace
./awm status ~/AI-Workspace          # one-screen overview: projects/files/pending/installers/dupes/vault counts/recent changes
./awm doctor ~/AI-Workspace          # health check: index consistency, dead paths, misplaced sensitive files, loose permissions
./awm search ~/AI-Workspace --keyword tracker --json   # --json for scripts/AI callers
python3 awm.py init ~/AI-Workspace
python3 awm.py add-project ~/AI-Workspace --name demo-project --alias demo --keywords demo
# ↑ add-project takes only the workspace root positionally; the project name must use --name
python3 awm.py ingest ~/AI-Workspace ~/Downloads     # recursively file the whole tree, keeping relative structure; caches skipped and counted
python3 awm.py passport-export ~/AI-Workspace --project demo-project  # project passport .oph/project.json (open format, sensitive counted only)
python3 awm.py passport-import-preview ~/AI-Workspace --file <passport path>  # read-only preview; --confirm applies, conflicts never overwrite
python3 awm.py storage-register ~/AI-Workspace --label "External SSD" --path /Volumes/ExternalSSD  # register one external drive
python3 awm.py storage-auto-config ~/AI-Workspace --device "External SSD" --idle-days 90 --min-size-mb 100  # set rules once, then automatic move/pull
python3 awm.py storage-auto-run ~/AI-Workspace       # run automation and report (schedulable; --dry-run previews)
python3 awm.py storage-list ~/AI-Workspace           # device online state and asset locations; manual move/pull is fallback only
python3 awm.py projects ~/AI-Workspace               # short project summary
python3 awm.py search ~/AI-Workspace --project demo-project --type 视频
python3 awm.py search ~/AI-Workspace --keyword tracker --limit 5
python3 awm.py sync ~/AI-Workspace                   # update index after manual moves/renames
python3 awm.py undo ~/AI-Workspace                   # undo the last filing batch
python3 awm.py watch ~/AI-Workspace ~/Downloads      # keep watching; file once stable (Ctrl-C to stop)
python3 awm.py watch ~/AI-Workspace ~/Downloads --once   # test mode: one pass, then exit
python3 awm.py dupes ~/AI-Workspace                  # duplicate groups and reclaimable space
python3 awm.py installers ~/AI-Workspace             # installer list and cleanup suggestions
python3 awm.py search ~/AI-Workspace --type 安装包    # installers are searchable too
python3 awm.py vault-put ~/AI-Workspace ~/some-key.txt --zone outer  # outer zone (grantable)
python3 awm.py vault-put ~/AI-Workspace ~/backup-codes.txt            # default: inner zone
python3 awm.py grant ~/AI-Workspace --file <file-id-or-name> --tool codex  # one-file, time-limited grant (30 min default)
python3 awm.py fetch ~/AI-Workspace <grant-code> --tool codex --project demo-project  # AI redeems it (one-time)
python3 awm.py configure ~/AI-Workspace <grant-code> --tool new-ai --provider openai --project demo-project
# ↑ config center: local code injects .env (mode 600); output shows provider/path/field names, never the secret
python3 awm.py grant ~/AI-Workspace --file profile.json --tool codex --fields email,phone --purpose "sign up for X"
# ↑ field-level grant for personal data: only those fields, purpose required
python3 awm.py profile ~/AI-Workspace <grant-code> --tool codex --purpose "sign up for X" --json
# ↑ returns only the granted plain fields; password fields return a fill placeholder, never plaintext
python3 awm.py grant ~/AI-Workspace --file profile.json --tool codex --fields email,accounts.example.password --purpose "log in to example" --site example.com
# ↑ password-delivery grant: account field + password field + purpose + target site, all bound
python3 awm.py deliver ~/AI-Workspace <grant-code> --tool codex --purpose "log in to example" --site example.com --password-field accounts.example.password --dest ~/vault-import
# ↑ local code delivers credentials via adapters; password never shown to AI; if all channels fail, stop for the user (exit code 3)
python3 awm.py vault-encrypt ~/AI-Workspace ~/backup-codes.txt   # encrypt into inner zone (AES-256-GCM + scrypt, interactive password)
python3 awm.py vault-decrypt ~/AI-Workspace enc-xxxx.awmenc      # decrypt back (forgotten password = unrecoverable)
python3 awm.py templates ~/AI-Workspace              # config template library (.env/json/toml)
python3 awm.py scan-secrets ~/AI-Workspace           # scan text files for secret shapes (path/line/type only)
python3 awm.py grant-requests ~/AI-Workspace         # pending AI grant requests (confirm locally, no codes via chat)
python3 awm.py grant-approve ~/AI-Workspace <request-id> # approve yourself (or click in awm gui)
python3 awm.py standing-grant ~/AI-Workspace --tool codex --fields email,name --purpose "sign up for X"
# ↑ standing grant for plain fields: common ≤90 days / sensitive-plain ≤7 days / passwords never
python3 awm.py audit ~/AI-Workspace                  # audit log: grants/fetches/config/profile/password delivery
python3 awm.py status ~/AI-Workspace --json          # status/projects/search/dupes/installers/audit/doctor all support --json
python3 awm.py model-config ~/AI-Workspace           # local model config (off by default): Qwen3-4B / Qwen3-VL-4B / Qwen3-Embedding-0.6B / whisper small
python3 awm.py model-config ~/AI-Workspace --enable  # enable after installing Ollama + models (keep_alive=0, freed after use)
python3 awm.py classify ~/AI-Workspace               # local model picks a project for pending files; low confidence stays pending
python3 awm.py summarize ~/AI-Workspace              # one-line summary + tags into the index
python3 awm.py search ~/AI-Workspace --keyword invoice --semantic  # semantic search, falls back to keywords
python3 awm.py tools-detect ~/AI-Workspace            # detect installed AI tools and how each adapts
python3 awm.py adapt ~/AI-Workspace                   # generate rules + MCP snippets into a staging folder (real configs untouched)
python3 awm.py link-project ~/AI-Workspace --tool cursor --project demo-project --tool-dir ~/CursorProjects/demo-project --migrate
# ↑ bridge a tool-specific project dir (symlink/junction) to the unified project; one copy of the files; --undo removes the bridge
python3 awm.py watch-tools ~/AI-Workspace --once      # watch known tool dirs; new projects get registered + migration hint (--auto-link to bridge)
```

- **status**: one-screen overview — project count, files per project, total
  files, pending count, installer count/size, reclaimable duplicate space,
  outer/inner vault counts, last 5 changes. No sensitive names or paths.
- **doctor**: six checks — directory structure, dead paths (plain files named,
  sensitive counted only), sensitive files misplaced in ordinary areas (count
  only), unregistered files, loose permissions (vault dirs should be 700,
  files and `.env` 600), expired grant codes. Each finding suggests a next
  step. Exit code 1 if anything is wrong, 0 when healthy.
- **--json**: `status/projects/search/dupes/installers/audit/doctor` emit
  structured JSON from the same data layer as the text output; sensitive
  content is counts only.

Filing order: sensitive files > duplicates > installers > project match >
pending.

- **Installers**: dmg/pkg/exe/msi/appimage/deb/rpm/apk/iso go to the
  installer area, get indexed, and are reported with total size and cleanup
  suggestions. Nothing is deleted automatically.
- **Duplicates**: ingest computes SHA-256. One copy goes to the project; the
  rest are registered as duplicates. `dupes` lists groups and reclaimable
  space; `search` returns only the kept copy (`--include-dupes` to include
  the rest); `undo` restores everything.
- **Sensitive vault (layered)**: file names matching word-boundary patterns
  like backup-codes/password/secret/token/api-key, or extensions like
  .pem/.key/id_rsa, are treated as sensitive based on the name only — content
  is never read and no content hash is stored. Ordinary words like
  "tokenizer"/"secretary" and system files inside app bundles don't trigger
  false positives. Auto-detected sensitive files go to the **inner zone**
  (safest default). Directory mode 700, file mode 600 where the OS allows.
  - **Inner zone**: not exposed through commands or MCP. No command returns
    its file names or paths, `grant` refuses inner-zone files, and the audit
    log records only a placeholder, never a name.
    **Honest boundary**: this is directory permissions plus a rules layer
    under the same OS account. It prevents accidental reads and stops
    MCP-only tools (no terminal, no file access), and approval/grant CLI
    commands require a human to type APPROVE in a terminal — non-interactive
    calls are refused. It does **not** stop an AI running with a terminal
    under the same OS user account from reading files directly or simulating
    terminal input; pure software cannot provide OS-level isolation. For
    strong isolation use `vault-encrypt`, the OS keychain, a sandbox, or a
    separate OS user. See SECURITY.md.
  - **Encryption (`vault-encrypt`/`vault-decrypt`)**: inner/outer files can
    be encrypted with your password. The Python standard library has no AES,
    so this uses the mature optional dependency `cryptography`
    (AES-256-GCM + scrypt key derivation, OWASP parameter tier):
    `pip install cryptography` or `pip install "ai-workspace-manager[crypto]"`.
    **If the library is missing it errors clearly with the install command
    and does not encrypt — it never rolls its own crypto.** It also avoids
    the openssl CLI (passwords in argv leak via the process list). The
    password is entered interactively without echo (scripts may use the
    `AWM_VAULT_PASSWORD` env var, visible to same-user processes — prefer
    interactive entry), never passed as a CLI argument, never logged.
    Inner-zone ciphertext uses opaque names (`enc-xxxx.awmenc`); the original
    name lives only inside the ciphertext. Outer-zone files default to
    `<name>.awmenc` and can't be granted/configured until you decrypt them.
    After encrypting, it verifies by decrypting before overwriting the
    plaintext (`--keep-original` to keep it; note SSDs don't guarantee
    physical erasure). Chunked encryption with integrity checks: wrong
    password, tampering or truncation are all rejected with no partial
    output. **A forgotten password cannot be recovered — there is no reset
    or backdoor.** Keep it in a password manager.
  - **Outer zone (grantable)**: for sensitive files you sometimes let an AI
    use for one task. Only you can put files there (`vault-put --zone outer`);
    AI still can't enter directly. With `grant` you authorize **one file**,
    for **one AI tool**, for **this task**, producing a one-time code
    (single file, expires in 30 minutes by default, dead after use; only the
    code's hash is stored). The AI redeems it with `fetch` and gets only that
    one file (copied into a project folder or `--dest`). No grant, expired,
    already used, wrong tool, or inner-zone file — all rejected.
  - Every grant and fetch is written to `.index/audit.log` (time, file, tool,
    result — never content). View it with `audit`.
  - **Config center (outer zone)**: API keys and provider configs live in one
    place, e.g. `providers.json`
    (`{"providers": {"openai": {"api_key": "...", "base_url": "...", "model": "..."}}}`).
    A new AI tool gets configured via your grant instead of copy-pasting keys
    into every tool. The key design point is **local injection — secrets
    never enter model context**: the AI only calls
    `configure <grant-code> --tool <tool> --provider <name> --project <project>`,
    and local code reads the profile and writes the target config file
    (`.env`, or `tool-config.json` with `--format json`, mode 600; existing
    `.env` entries are replaced by name, the rest kept). Output shows only
    the provider name, written path and field names — **never the secret
    value** — and the audit log doesn't record secrets either. No grant /
    expired / used / wrong tool / profile not in outer zone: rejected, and
    grants are one-time. The rules file also tells AI tools never to ask you
    to paste keys into chat and never to read written config files into
    context. **Template library**: `awm templates` lists formats for common
    tools (generic-env/json/toml, openai-env, anthropic-env, deepseek-env,
    ollama-env, claude-code-json merging into `.claude/settings.json` env,
    codex-toml writing `[model_providers.<provider>]`, n8n-env).
    `configure --template openai-env` writes in that template's format/file/
    field mapping; `--format toml` also works. Missing required template
    fields are rejected before the grant is consumed. Honest boundary: the
    written config file itself contains the secret (mode 600). **Read
    interception**: injected files are registered on a blocklist, and
    `search` / MCP `search_files` / `get_file` / `recent_changes` /
    `project_summary` / `sync` registration all filter out `.env`,
    `tool-config.*`, `providers.json`, `profile.json`, `vault-import-*.json`,
    `*.awmenc`, private-key-shaped names and registered injected configs —
    no names or paths returned. This is index/MCP-layer interception plus
    rules; an AI with raw filesystem access could still bypass it, which is
    why tool sandboxing is the longer-term answer.
  - **Personal profile (outer zone)**: email/phone/name/date of birth/gender
    etc. live in one outer-zone `profile.json`
    (`{"profile": {"name": "...", "email": "...", "phone": "...",
    "birth_date": "...", "gender": "...", "password": "...",
    "accounts": {"example": {"username": "...", "password": "..."}}}}`;
    a flat structure works too). When an AI needs details for sign-up or
    login, grants are **field-level**: you run
    `grant --file profile.json --tool <tool> --fields email,phone --purpose "sign up for X"`
    — only those fields, purpose required — and the AI calls
    `profile <grant-code> --tool <tool> --purpose "sign up for X"` (optionally
    `--fields` for a subset, `--json` for structured output) to get just the
    granted plain fields for form-filling. Ungranted fields aren't returned
    (names only); wrong purpose / expired / used / wrong tool are rejected;
    grants are one-time. **Password-class fields (password and per-account
    passwords) are never returned in plaintext, even when granted** — only a
    "filled locally / available" placeholder. Actual filling is done by local
    code, never through model context. A field-level grant can't be used to
    `fetch`/`configure` the whole profile file (no bypassing field limits),
    and a whole-file grant can't read profile fields. The audit log records
    field names and purpose only, never values. **Field tiers**: common plain
    (email/name/username…), sensitive plain (phone/birth_date/address and
    unknown fields, classified conservatively), password-class (never
    plaintext). **Standing grants**: pre-approve with
    `standing-grant --tool codex --fields email,name --purpose "sign up for X"`
    and the AI can fetch plain fields by tool+purpose without asking each
    time (`profile --standing`, or MCP `get_profile` without a code). Common
    plain max 90 days, sensitive plain max 7 days, **password-class can
    never be a standing grant**; use-count limited, every use audited,
    managed via `standing-list`/`standing-revoke` and revocable in the GUI.
    **Local grant confirmation**: an AI can request access via MCP
    `request_grant` (type profile/deliver/configure/fetch; records tool,
    purpose and field names only, no values), which fires a local
    notification (no field values in the body, so lock screens don't leak).
    You approve or reject in the local GUI or via CLI
    `grant-requests`/`grant-approve`/`grant-reject` after checking the field
    tiers. The AI polls `grant_request_status` and, once approved, claims the
    grant code exactly once (the code is generated only after approval, never
    stored in plaintext, and expires if unclaimed for 10 minutes) — **grant
    codes no longer travel through chat**.
  - **Password delivery adapters (`deliver`)**: passwords never go to the AI,
    but local code may also lack permission to fill a browser/app form. The
    answer is to deliver site credentials straight into the AI tool's own
    password vault (e.g. a Secure Vault–style store), degrading gracefully
    channel by channel. The field-level grant must include **account field +
    password field + purpose + target site**
    (`grant --fields email,accounts.example.password --purpose "log in to example" --site example.com`;
    the site is bound into the grant so credentials can't be replayed
    elsewhere). The AI calls
    `deliver <grant-code> --tool <tool> --purpose "log in to example" --site example.com --password-field accounts.example.password --dest <import-dir>`
    and local code tries channels in order (each is an adapter interface):
    1. **tool-vault**: the target tool's password vault. Currently a file
       import adapter: writes an import package JSON to `--dest` (mode 600,
       contains the credentials; output shows only the path, never password
       or account values), which you then import through the tool's official
       flow. Real tools must go through their official API/import/security
       card; **if a vault is closed to external writes, this channel reports
       unavailable and degrades — it never forces its way in.**
    2. **keychain**: writes to the OS keychain for real (service name
       `awm:<site>`). The password travels only via stdin, never argv/process
       lists: macOS uses `security -i` interactive mode reading commands from
       stdin and verifies the entry exists (without reading the password
       back); Linux uses `secret-tool store` reading from stdin; Windows
       `cmdkey` would put the password on the command line (forbidden), so it
       uses a PowerShell script file (no secrets in the script) + password
       via stdin + CredWrite. Honest limits: passwords containing newlines
       can't use the stdin channel and degrade automatically; macOS special
       quoting and Windows CredWrite are not yet validated on real machines,
       and failures degrade to the next channel — never to the AI.
       `deliver --no-keychain-write` detects without writing.
    3. **browser-fill**: browser autofill injection via the companion
       extension and page permissions.
    4. **user-fill** (fallback): if nothing else works, **stop and let the
       user type it** (exit code 3 is the stop signal), prompting them to
       fill it on the target site or in the tool vault's security card.
    **No channel failure ever falls back to showing the password to the AI**;
    the AI sees only site/channel/attempt results. Grants are one-time:
    validation atomically marks the grant used before delivery, and failure
    still consumes it. Wrong site/purpose/tool, ungranted fields, or an
    unbound site are all rejected. Every delivery is audited with
    site/channel/result/field names only, never the password.
  All AI tools must stay out: `init` generates `AGENTS.md` and
  `.ai-workspace-rules.json` at the workspace root spelling out the layered
  rules (inner zone absolutely off-limits, outer zone only via grants);
  `search`/`projects`/`sync`/`dupes`/`installers` all exclude vault content,
  queries return only outer/inner counts with no names or paths, and if a
  sensitive file is moved out of the vault, `sync` immediately moves it back
  to the inner zone. Note: an unencrypted vault is isolation, not encryption
  — anyone who can log into this computer may still open it. Encrypt
  important files with `vault-encrypt`, and keep critical secrets in a
  password manager. **Secret-shape detection in content**: text files whose
  content matches high-confidence secret shapes (private key headers, AKIA,
  ghp_, sk-ant-, sk-proj-, AIza, xox, …) are flagged by type only (values
  never recorded) and moved to the inner zone at filing time; `scan-secrets`
  scans existing files reporting path/line/type for manual cleanup, and
  `doctor` summarizes counts. False positives are possible — confirm
  manually. Medium-confidence shapes (generic assignments, JWT, Bearer) only
  warn; they don't auto-move.
- **watch**: standard-library polling. A file is filed once its size/mtime
  are stable (3 seconds by default), so half-downloaded files aren't grabbed.
  `--interval/--stable` tune it; `--once` is a one-pass test mode.

Ownership scoring is deterministic and model-free: file-name hits on project
name/alias/keywords weigh most, then archive-internal file names, then text
content. Only a unique top score above zero auto-files; ties and zero scores
go to pending.

## Local small-model enhancement (optional, off by default)

Default lineup: Qwen3-4B for text (classification/summary), Qwen3-VL-4B for
vision (cover-frame judgment), Qwen3-Embedding-0.6B for semantic search, and
whisper small for transcription (whisper.cpp and faster-whisper supported).
Ollama is the preferred runtime (local HTTP). `model-config` views/edits the
config: enabled flag (off by default), endpoint, the four model names,
keep_alive=0 (wake on demand, free memory right after), confidence gate 0.7
by default; stored in `.index/model-config.json`. Without Ollama/models, all
core features still work fully automatically.

- `classify`: only touches pending files the rules couldn't place. The model
  gets the candidate project list plus file name/type/a small text excerpt and
  must return JSON (project + confidence + reason). Local code validates the
  project is a candidate and confidence clears the gate before moving
  anything (recorded as a batch, undoable). Low confidence or "can't tell"
  stays pending — no guessing. `--dry-run` only reports suggestions.
- `summarize`: one-line summary + tags for non-sensitive documents, stored in
  the index (summary/tags) and shown in search results.
- `search --semantic`: local embedding model + local cosine ranking, few
  results only; vectors are cached in the index. If disabled/unavailable it
  falls back to keyword search and says so.
- Degradation: disabled, Ollama not running, model not downloaded, timeout,
  invalid JSON — all produce a clear message and leave files untouched. No
  crashes, no random moves.
- Red line: **vault files are never sent to a model** (outer or inner zone).
  The model advises; local code decides.
- Note: local model quality varies by machine and model — try a small model
  first and check classification accuracy, summary quality and memory use.
  Vision judgment and transcription are wired in (see below); quality varies.

### Auto-connecting models you already run locally

No manual config if you already have local models deployed:

- `model-discover`: probes local Ollama (11434) / LM Studio (1234) /
  llama.cpp server (8080) endpoints (127.0.0.1 only, short timeout), lists
  deployed models and matches them to tasks (text classification/summary,
  vision, embedding, transcription; strong Chinese and sensible size
  preferred, Qwen family first). If nothing is found it suggests installs —
  it **never downloads large models automatically**.
- `model-autoconnect`: one command writes the matched config and enables the
  enhancement layer (text/embedding may match across endpoints, e.g. text on
  Ollama and embeddings on LM Studio). LM Studio/llama.cpp go through the
  OpenAI-compatible API (/v1/chat/completions, /v1/embeddings), so
  classify/summarize/semantic search work there too.
- whisper.cpp is detected by command presence (whisper-cli etc.);
  transcription itself is available via `transcribe` (see below).

### Fine-tuning prep (optional, later)

- `finetune-export`: exports filed results and your correction history as
  de-identified training JSONL (train/eval split) — no vault content, no
  personal-data values, no paths; `--hash-names` hashes file names.
  **Your data is never uploaded by default**; the export stays on this
  machine.
- Fine-tuning guidance: Qwen3-4B LoRA/QLoRA; ≥300 examples to experiment,
  ≥1000 before a serious run; evaluate, then quantize back into Ollama.

## MCP entry point (AI tools query the index directly)

`awm_mcp.py` is a standard-library MCP stdio server (JSON-RPC, zero
dependencies). It lets Claude Code / Codex and similar tools query the index
first and get a few precise results — no disk scanning, no whole-index dumps
into context, real token savings.

Tools (20):

| Tool | What it does |
|---|---|
| `list_projects` | Short project list: name / file count / aliases |
| `search_files` | Search the index by keyword/project/type; default 5, max 20, compact results |
| `project_summary` | One project: totals, counts by type, key files, recent changes |
| `recent_changes` | Recently changed files (filter by project/hours) |
| `get_file` | Current path by file ID — still correct after moves/renames + sync |
| `fetch_file` | Redeem a user grant code for one outer-zone file (single-file, expiring, one-time) |
| `configure_tool` | Local code injects provider config via grant code; secrets stay out of context |
| `get_profile` | Personal fields via field-level grant or standing grant; plain fields only, passwords as fill placeholders |
| `request_grant` | AI requests access (type/tool/purpose/field names, no values); waits for local user confirmation |
| `grant_request_status` | Check a grant request; after approval, returns the code exactly once |
| `request_browser_fill` | AI requests browser-extension form filling (site/field names/purpose/tool, no values); user confirms in the extension |
| `fill_request_status` | Check a fill request; status/site/field names/filled field names only, never values |
| `lock_file` / `unlock_file` | Per-file locks for concurrent AI tools (tool name + expiry) |
| `prepare_feedback` | AI prepares feedback/a bug report for the user: locally redacted, pre-filled issue link, never auto-submitted |
| `relay_create` / `relay_read` / `relay_accept` | Structured project relay records for cross-tool handoff; sensitive content auto-excluded, records are untrusted data |
| `passport_preview` | Read-only project passport mapping/missing/conflict preview; applying an import is user-only via CLI --confirm |
| `storage_list` | Read-only external-drive online state and asset locations; rules/moves are user CLI only |

Security boundaries: the vault and injected configs never return
names/paths/content — only outer/inner counts. Duplicates are excluded by
default. `fetch_file`/`configure_tool`/`get_profile` require a one-time grant
code (or a standing grant for `get_profile`) — **direct grant/approve is
deliberately not an MCP tool, so an AI cannot authorize itself**: it can only
`request_grant`, you confirm in the local GUI/CLI, and the AI claims the code
once, with no codes traveling through chat. Browser filling works the same
way: **approval is not an MCP tool; an AI cannot approve its own request.**
It can only `request_browser_fill` (no field values), you review
site/field names/purpose/requesting tool in the extension popup and confirm
(or manage via CLI `requests`/`approve`/`reject`), and only then does the
extension fetch fields via the native host and fill the current page
(passwords go straight into the password field). Unapproved / rejected /
expired / used / wrong-site requests are all refused; requests are one-time.
Via `fill_request_status` the AI learns only success/failure and which field
names were filled — never passwords or values.

Setup examples. Claude Code (`.mcp.json` in the project root), Cursor, or any
tool supporting `mcpServers` JSON:

```json
{
  "mcpServers": {
    "ai-workspace-manager": {
      "command": "python3",
      "args": ["/absolute/path/ai-workspace-manager-prototype/awm_mcp.py", "/absolute/path/AI-Workspace"]
    }
  }
}
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.ai-workspace-manager]
command = "python3"
args = ["/absolute/path/ai-workspace-manager-prototype/awm_mcp.py", "/absolute/path/AI-Workspace"]
```

Replace both paths with real absolute paths on your machine: first this
repo's `awm_mcp.py`, then your initialized unified workspace root (or omit the
second argument and set the `AWM_ROOT` environment variable). Restart the AI
tool and it can find files via `list_projects` / `search_files`.

Claude Code non-interactive gotcha: `--allowedTools` is variadic and will
swallow a following prompt, leaving no prompt at all. Put the prompt before
`--allowedTools`, or use the equals form:

```bash
# Right: prompt first
claude -p "Call only ai-workspace-manager list_projects and search_files for demo, report results" \
  --allowedTools "mcp__ai-workspace-manager__list_projects,mcp__ai-workspace-manager__search_files"
# Also right: equals form
claude -p --allowedTools="mcp__ai-workspace-manager__list_projects" "List projects"
# Wrong: --allowedTools before the prompt eats the prompt as a tool name
# claude -p --allowedTools "mcp__..." "List projects"
```

`python3 test_mcp.py` verifies the MCP entry point (subprocess JSON-RPC, temp
dirs only): initialize negotiation, no grant tool in tools/list, search hits
with duplicates excluded, sensitive names/paths unfindable, get_file correct
after a move, configure_tool succeeds by code with no secret in output and
second use refused; get_profile returns only granted fields with password
placeholders, wrong purpose and reuse refused, audit log value-free;
request_browser_fill leaks no values, fill_request_status returns
status/field names only, CLI reject works, and tools/list has neither direct
grant nor approve/reject (only request_grant).

## Plugins (VS Code / Cursor + AI rule packs + browser extension)

`plugins/` holds the plugin packages; see `plugins/README.md` for install
details (Chinese).

- `plugins/vscode/`: VS Code / Cursor extension source (`package.json` +
  `extension.js`, plain JavaScript, no build step). Four command-palette
  commands: search files, status, doctor, ingest Downloads. The first three
  call `awm ... --json` and display results; the vault shows outer/inner
  counts only. Search results can open ordinary files, but any path
  containing the vault folder is refused. Ingest moves files, so it asks for
  confirmation first, and the batch can be undone with `awm undo`. Settings:
  `workspacePath`, `awmPath` (absolute path to `awm.py`), `pythonPath`
  (`python3` on macOS/Linux, often `py` on Windows), `downloadDir`,
  `searchLimit`. Dev mode: open `plugins/vscode/` in VS Code/Cursor and press
  F5. For distribution, package a VSIX and install locally; the extension is
  not on the marketplace yet.
- `plugins/ai-rules/AGENTS.md`: rule template for Codex and other tools that
  read `AGENTS.md`.
- `plugins/ai-rules/CLAUDE.md`: rule template for Claude Code.
  Both tell the AI to query the MCP/CLI index first and take only a few
  results, never scan the disk; stay out of the vault by default (inner zone
  absolutely forbidden, outer zone only via one-file/one-time/expiring user
  grants); configure API keys via `configure` local injection, never ask the
  user to paste keys into chat or read config files into context; fetch
  personal data via field-level `get_profile`/`profile`, only granted fields,
  never ask for password plaintext. Replace `<AWM_ROOT>` and `<AWM_PY>` in
  the templates with real absolute paths before use.
- `plugins/browser-extension/`: the "AWM Fill Assistant" browser extension
  (Chrome MV3 primary, same code for Edge, `manifest.firefox.json` variant
  for Firefox). It fills personal data/passwords in the browser using your
  one-time grants. Two entry points: (1) AI-initiated fill requests (MCP
  `request_browser_fill`, site/field names/purpose/tool only) — the popup
  lists pending requests and you review and click "confirm fill" to approve
  (or reject; CLI `requests`/`approve`/`reject` also manage them; the AI
  cannot approve its own request); (2) manually paste a one-time grant code.
  The popup shows field names only (passwords as ••••••, never values). The
  background script talks over Native Messaging to the local program
  `native-host/awm_native_host.py` (length-prefixed JSON; peek/list_requests
  return field names without consuming anything; fill/fill_request verify the
  site binding and atomically consume before returning values). The content
  script injects only after your confirmation, recognizes
  email/username/password/phone/name/date-of-birth/gender/address fields by
  autocomplete/type/name, fills only granted fields, fires input/change
  events, and refuses when the domain doesn't match the grant binding.
  Minimal permissions: activeTab/scripting/nativeMessaging/downloads/storage/
  tabs (tabs exists only so a completed download can read its source page
  title/URL to infer which project a random-named file belongs to — page
  content is never read; without it, activeTab isn't active at download time
  and title/URL come back empty). No always-on site access. Passwords travel
  only through the local channel into the form — never into AI context, never
  logged. Install: `native-host/install_native_host.py` registers the local
  program (Chrome/Edge/Firefox, macOS/Windows paths and registry), then load
  the extension in developer mode; see `plugins/browser-extension/README.md`
  for the full guide. Verified: manifests are valid JSON, JS passes
  `node --check`, native-host tests cover peek/list_requests value-free,
  fill/fill_request field delivery, unapproved refusal, wrong-site refusal,
  reuse refusal, value-free audit. On Chrome, the full flow is validated:
  AI requests, you confirm in the popup, the form fills; reuse and
  wrong-domain are both refused. Notes: the outer-zone profile must be named
  `profile.json`; the grant `--tool` for the extension is fixed as
  `browser-extension` (not browser-fill); grants containing password fields
  must bind a site with `--site`; local test login pages need an http local
  server — `file://` is rejected by site validation. Limits: Edge/Firefox
  not yet validated; cross-origin iframe/Shadow DOM forms may not be
  recognized; CAPTCHAs/human verification are never filled.

Checks: `package.json` is valid JSON, `extension.js` passes `node --check`,
and CLI `status/search/doctor --json` fields were run against a sample
workspace. Limits: not published to extension marketplaces yet; rule
templates rely on AI compliance, they are not hard enforcement.

## AI tool detection and unifying project paths

Tools start projects differently: Codex/Claude Code work in the current
directory; Cursor/VS Code/Windsurf/Trae treat whichever folder you open as
the workspace; closed desktop apps (Doubao, Jimeng, …) drop artifacts into
Downloads. Per-tool adaptation lives in the registry in `awm_tools.py`, each
entry labeled with an evidence level. **No tool offers a changeable "default
project root" setting** (within what we've verified), so unified paths come
from three layers:

1. **Detect** (`tools-detect`): scans known app/config/command locations on
   macOS/Windows/Linux (Codex, Claude Code, Cursor, VS Code, Windsurf/Devin,
   Trae, ChatGPT desktop, Doubao, Jimeng, Ollama, LM Studio), checking
   existence only, never reading config contents. Re-run after installing a
   new tool and it shows up. Config/rules/MCP locations: Codex
   `~/.codex/config.toml` + AGENTS.md (MCP shared with ChatGPT desktop),
   Claude Code project `.mcp.json` + CLAUDE.md, Cursor `~/.cursor/mcp.json` +
   .cursor/rules, VS Code `~/.copilot/mcp-config.json` (the old
   `.vscode/mcp.json` is deprecated), Windsurf
   `~/.codeium/windsurf/mcp_config.json` (path varies by version after the
   Devin rename), Trae via Settings > MCP JSON paste or project
   `.trae/mcp.json`, Ollama models in `~/.ollama/models`. Cursor/Windsurf/
   LM Studio entries are official-docs-plus-secondary (partial); Doubao/Jimeng
   paths are not officially verified (unverified).
2. **Adapt** (`adapt`): generates a rules snippet (pointing at the unified
   workspace, one directory per project, query the index first, stay out of
   the vault) plus an MCP config snippet in each tool's real format and a
   README, into a staging folder in the workspace. **It never edits real tool
   configs** — you merge after reviewing.
3. **Bridge** (`link-project`): a tool-specific project directory becomes a
   symlink (directory junction on Windows without symlink permission) to
   `projects/<project>` in the unified workspace. The tool thinks it's in its
   own folder; the files exist exactly once and both sides read/write the
   same files. Non-empty dirs are refused by default; `--migrate` moves
   content first (name conflicts refused); empty dirs need `--replace-empty`;
   links pointing elsewhere are refused; `--undo` removes the link and
   restores an empty directory, files stay safe in the workspace. Bridges are
   registered in the index.
4. **Watch** (`watch-tools`): scans known tool candidate project/output dirs
   (e.g. Doubao's documents folder); new projects are registered in the index
   with a migration hint, without nagging twice. `--auto-link` migrates and
   bridges automatically; continuous by default, `--once` for one pass;
   `--scan-dir toolid=dir` adds custom dirs.

Limits: closed desktop apps (Doubao/Jimeng/ChatGPT desktop) can't change how
they create projects internally — only download collection
(`ingest`/`watch`) plus watch-tools discovery, migration and bridging.
Open tools can't change their "new project" UI either; unification comes
from rules + MCP + opening the unified project folder directly + bridging.
Session/memory stores like `~/.claude/projects` are not project file
directories — don't bridge them.

## Version lineage / concurrent AI locks / first-time import

**Version lineage**: the files table carries
`parent_id/version_no/is_final/source_tool`. Files in the same project with
the same base name (after stripping `-v2`/`-final`/`-2`-style suffixes) are
recognized as new-version candidates on filing/import and chained
automatically; the new version becomes the current final by default.
`search` (including MCP/semantic) returns only final versions;
`--all-versions` includes older ones, so AI tools stop working from stale
copies.

```bash
awm version <workspace> --parent <parent-id> --path ~/new-cut.mp4 --tool codex  # register a new version (copies in by default)
awm version <workspace> --parent <parent-id> --file <indexed-file-id> --tool claude
awm history <workspace> --file <file-id>      # version chain: number/path/source tool/final ★
awm mark-final <workspace> --file <file-id>   # change which version is final
awm search <workspace> --keyword ep01 --all-versions
```

**Concurrent AI locks**: lock before editing. Locks record tool name + expiry
(30 minutes default) and auto-release when expired. While locked, other tools
are refused lock/unlock/move (classify/undo) with a message naming the
holder; the same tool re-locking renews; only the holder can unlock, and you
can `--force`. MCP exposes `lock_file`/`unlock_file` (20 tools total).

```bash
awm lock <workspace> --file <file-id> --tool codex --minutes 30 --note "editing scene 3"
awm locks <workspace>                 # current locks
awm unlock <workspace> --file <file-id> --tool codex
```

**First-time import wizard**: bring old files in once. Scan for a plan first
(nothing moves), then import on confirmation.

```bash
awm import-scan <workspace> ~/Documents/old-files     # project candidates/counts/sizes/dupes/sensitive counts, no moves
awm import-apply <workspace> ~/Documents/old-files    # copy-import by default, originals untouched, whole batch undoable
awm import-apply <workspace> ~/Documents/old-files --mode move
```

Import rules: top-level folders become projects (created if missing, merged
if present, relative subpaths preserved); loose files are scored into a
project or pending; sensitive files go to the inner zone (count only, no
names shown); duplicates to the duplicate area; installers to the installer
area; same-name files chain as versions automatically. Directory bundles
like `.app`/`.bundle`/`.framework` import as single entries into the
installer/backup area — internals aren't expanded or hashed, and system files
inside don't count as sensitive false positives. Note that
`tools-detect <root>` and `import-scan <root> <source_dir>` both require the
workspace root; macOS has no GNU `timeout` by default, so stop the GUI with
Ctrl-C. Undoing a copy-import deletes the workspace copies; originals are
untouched.

## GUI (local web)

No command line needed: `awm gui <workspace>` (or `python3 gui.py <workspace>`)
starts a local web UI — standard-library http.server, zero dependencies,
**bound to 127.0.0.1 only**, with a random token in the startup URL (so other
local web pages can't call the approve/assign endpoints cross-site). Don't
share the token URL. `--port` changes the port, `--no-open` skips opening the
browser, Ctrl-C stops it.

Features: overview, project list, file search, pending list with
click-to-assign (moves into the project's download-archive folder, updates
the index, undoable, correction audited), recent changes, duplicate/installer
reports, pending fill requests, pending grant requests (field tiers shown;
approve/reject by your click), standing grants with revoke, health check.
The vault shows counts only — no names, no paths, no passwords or field
values anywhere. No cloud sync or team features. The GUI also includes
first-time import confirmation (review the scan plan, exclude/rename/merge,
import only on confirm) and a one-screen audit view (summary counts +
filters; the log records no content/values/secrets). Click-assigning pending
files also teaches correction rules. No tray icon yet.

## More features (awm_ext.py)

Provided by `awm_ext.py`:

- **Background service** (`service-install/status/start/stop/restart/logs/
  uninstall`): really installs login autostart (macOS LaunchAgent /
  Windows scheduled task / Linux systemd user unit, current user only, no
  admin). The daemon runs `watch` auto-filing plus an optional GUI,
  restarts crashed children with exponential backoff, and keeps heartbeat
  and rotating logs under the workspace `.index/`. The GUI token is stored
  persistently and passed via environment — never in JSON output or logs.
  See `docs/service.md`.
- **Autostart generators** (`autostart`, kept): produce a macOS LaunchAgent
  plist and Windows startup files plus manual install notes. Generation
  only — use the service commands above to actually install.
- **Download source registration** (`register-source`/`sources`): the index
  gains `source_url/source_platform/source_task/source_page_title/source_page_url`;
  a pending-match table lets random-named files carry their source at ingest
  and file correctly by project hint. The browser extension registers
  completed downloads with their source page title/URL; without a hint, a
  unique title/URL keyword match infers the project (ties don't guess).
  Registration failures aren't silent — the popup shows the latest result,
  and local code writes `.index/native-host.log` only on failure (success
  writes nothing; a missing file is normal). See
  `docs/source-registration.md`.
- **Correction learning** (`correct`/`correction-rules`): fix a file's
  project once and token/platform/extension rules are learned, so similar
  downloads score into the right project next time. GUI click-assign learns
  the same way.
- **Vision/transcription** (`vision`/`transcribe`): a local vision model
  (Ollama/OpenAI-compatible) describes images and suggests a project
  (suggestions pass an evidence gate: the description/OCR must contain
  project keywords, and quoted terms in the evidence explanation are
  verified); transcription supports the whisper.cpp command and the optional
  faster-whisper package (used only if already installed, local cached
  models only, no downloads; `--backend auto/whisper-cpp/faster-whisper`)
  and stores the transcript in the index. Disabled/missing backends degrade
  gracefully; sensitive files are refused; nothing is uploaded. Keyword and
  semantic search both cover summary/tags/vision_summary
  (description+OCR)/transcript, with `matched_fields` and a short
  `match_snippet` for context; cached vectors invalidate by semantic-text
  hash, so later transcripts/summaries/vision results re-embed automatically.
  Sensitive files never appear in search results and are never sent to the
  embedding model.
- **Adapt merge with confirmation** (`adapt-apply`/`adapt-restore`): dry-run
  plan by default; `--confirm` backs up first, then merges (JSON deep merge /
  idempotent marked text blocks), restorable afterwards.
  `detect-new-tools` diffs snapshots to report newly installed tools and can
  poll in the background.
- **Project context** (`project-init`/`project-context`): creates subfolders
  by project type (general/video/code/writing/data/design) and generates
  `PROJECT-CONTEXT.md`.
- **Old paths** (`old-path`/`path-history`): filing/correction/sync/import/
  cold-archive all record old→new addresses, backfillable from batch records.
- **Version state/compare** (`version-state`/`version-compare`):
  usable/draft/deprecated (deprecated hidden from search by default), plus
  metadata diff and text line deltas between two versions.
- **Locks enforced everywhere**: ingest same-base-name, import-apply, version
  parent, mark-final, sync, correct, version-state, cold-archive, project
  archive/revive, and GUI import/click-assign all check locks and refuse
  without half-executing.
- **Large/cold files** (`storage-report`/`cold-archive`/`cold-restore`):
  reports large/cold files with disk warnings; cold-archive only proposes by
  default, and on confirmation moves files to an external directory and
  registers them — the index still knows the current address.
- **Project lifecycle** (`project-lifecycle`): pause (auto-filing stops
  adding), archive (move to an archived-projects folder, index paths
  updated), revive.
- **One-screen audit** (`audit-screen` + GUI audit section); **English
  basics**: this file plus `awm help-en` for key CLI text.

## Archive listings, incremental changes, VSIX packaging

- **Archive-internal listings** (`archive-list`): zip/tar/tar.gz filing and
  sync register a read-only directory listing in the index (max 5000 entries,
  no extraction, no content reads). `search` finds archives by internal file
  names and returns `archive_hits`. Sensitive-shaped internal names are
  hidden, never stored in original form, and unsearchable. Older archives get
  backfilled on first `archive-list`; undo cleans listings up.
- **Incremental change feed** (`changes --since <seq>`): filing, sync path
  updates/new registrations and undo are recorded in a `changes` table and
  appended to `.index/changes.jsonl` (mode 600). Returns a `next_since`
  cursor so an AI starting work sees only what changed since last time
  instead of scanning everything. MCP `recent_changes` with `since_seq` uses
  the same incremental mode. Sensitive files are never recorded.
- **VSIX packaging** (`plugins/vscode/package-vsix.py`): pure standard
  library, no npm, produces a `.vsix` for offline "Install from VSIX" in
  VS Code/Cursor. Marketplace publishing follows the official flow separately.

## Tests

```bash
python3 demo.py        # full filing/vault/config-center loop demo
python3 test_mcp.py    # MCP entry point tests
python3 test_cli.py    # CLI tests: awm entry/grouped help/--json/status/doctor/error messages
python3 plugins/browser-extension/test_native_host.py  # browser extension local program tests
python3 test_model.py  # local model tests (mock Ollama: classify/low-confidence/degrade/summary/semantic/sensitive-never-sent)
python3 test_model_discover.py  # auto-connect + fine-tune export tests (mock Ollama/LM Studio)
python3 test_tools.py  # AI tool adaptation tests (mock home: detect/generate-without-touching-real-configs/bridge/undo/watch-tools)
python3 test_extras.py # version lineage/locks/first import tests
python3 test_ext_b.py  # extended features (autostart/source/correction learning/vision+transcribe mocks/adapt merge/import GUI/cold files/lifecycle/audit)
python3 test_gui.py    # GUI tests (local server + API: overview/search/click-assign/fill reject/doctor/token refusal)
python3 test_archive_changes.py # archive listings/internal-name search/sensitive-name hiding/incremental feed/VSIX packaging
python3 test_security.py # security tests (encryption round-trip/wrong password/tamper/local-confirm claim/tiered standing grants/keychain mocks/templates/read interception/secret-shape scan)
python3 test_feedback.py # feedback tests (redaction/issue URL generation/MCP prepare_feedback)
```

`demo.py` walks the whole flow with sample projects: 6 files auto-filed, 2
pending, 2 installers, 1 duplicate, 1 sensitive file into the inner zone
(mode 700); manual move/rename then `sync` updates paths; `search` returns a
few compact results (sensitive files unfindable by name/path, outer/inner
counts only; projects doesn't list vault content; AI rules file generated);
layered grants: outer-zone fetch succeeds, wrong tool refused, reuse refused,
expired refused, inner-zone grant refused without leaking name/path, no-code
refused, audit log records neither content nor inner-zone names; config
center: outer-zone `providers.json` (sample key) + `configure` succeeds,
output contains no sample key, written `.env` holds the config at mode 600,
reuse refused, audit log holds no secret; personal profile: field-level
grant email+phone returns only those two fields, ungranted birth_date not
returned, wrong purpose refused, field-level grant can't fetch the whole
profile, reuse refused, password fields (including per-account passwords)
return fill placeholders only, expired refused, audit records field
names/purpose only; password delivery: site-bound grant + tool-vault delivery
succeeds (no sample password/account values in output, import package
contains credentials at mode 600), wrong site refused, reuse refused,
unbound site refused, all-channels-down degrades to user-fill and stops
without printing the password, audit records site/channel/result only;
`watch --once` auto-files a new file; `undo` returns all 13 files from two
batches to the downloads folder. Samples live in `demo-workspace/` and
`demo-downloads/`; delete and re-run freely — real files are never touched.

## Known limits and roadmap

- watch is standard-library polling (watchdog/fsnotify would save power);
  the background service installs real login autostart (macOS LaunchAgent /
  Windows scheduled task / Linux systemd user unit); no tray icon or
  OS-level file events yet. Windows hardware and real Mac LaunchAgent
  loading still await on-device validation.
- Random-named media ownership: source registration + correction learning +
  vision/transcription are wired in (above); real model quality varies.
- Local models validated on real hardware (Qwen3-1.7B classify/summarize,
  embedding semantic search, Qwen3-VL-2B vision, faster-whisper
  transcription); the 4B tier is untested, and results vary by machine/model.
- Vault encryption is in (optional `cryptography` dependency, clear error if
  missing); unencrypted files are isolation only. Read interception is
  index/MCP-layer plus rules — an AI with raw filesystem access can bypass
  it; tool sandboxing is the longer-term enforcement.
- Password delivery: tool-vault needs each tool's official API/import/
  security card (closed vaults degrade); keychain validated on macOS (stdin
  password passing); Windows CredWrite not yet validated; browser-fill
  validated on Chrome (local test login page; Edge/Firefox untested);
  user-fill fallback works.
- Plugins: VS Code's four commands validated on real hardware, VSIX packager
  ready (offline install, not on the marketplace); Cursor and Edge/Firefox
  not yet validated (Chrome extension validated); no per-tool deep plugins
  yet.
- AI tool adaptation validated on macOS (detection, adapt generation, real
  Codex MCP calls); Windows junctions and merged snippets in
  Cursor/Windsurf etc. not yet validated; adapt-apply does backup + confirm
  merge (CLI confirmation, not a popup).
- OCR/transcription and semantic search run on local models and are validated
  on real hardware; version lineage/concurrent locks/first import/GUI are
  implemented (above), locks enforced on main entry points, visual import
  confirmation done; tray icon not yet implemented.
- Validated on macOS overall (core filing, Codex MCP, Chrome extension,
  VS Code, local models, keychain). Not yet validated: Windows, Edge/Firefox,
  Cursor on real hardware, the 4B model tier, and real Claude MCP calls.

## Feedback and bug reports

Hit an error, a misfiled file, a UI problem, or have a feature idea? Please
use [GitHub Issues](https://github.com/pengyicai203-gif/one-project-home/issues/new/choose)
(bug report / feature request / adapter request templates). For bugs, include
your OS and version, the command you ran, the full error output, and
`awm doctor <workspace>` output. **Never paste passwords, keys, personal data
or sensitive file names.** Security vulnerabilities go through `SECURITY.md`
privately — not public issues. Feedback drives fixes and iteration.

**Too lazy to type it all out? Let your AI report it.** Just tell your AI
"report this error for me": it asks your permission first, collects the
command and error, then calls the MCP tool `prepare_feedback` (or CLI
`awm feedback <workspace> --type bug --title <title> --body <description> --command <command> --error <error>`).
Everything is redacted locally first — secret shapes, emails, phone numbers
and home-directory paths are masked, and diagnostics contain only
OS/Python/version plus doctor counts, never sensitive names/paths/keys/
personal data — producing a pre-filled issue link. **It only generates the
link, never submits** — you open it, check it over, and hit submit yourself.

## Versions and rollback

Current version: v0.2.0. See `CHANGELOG.md` for the history. Every release is
tagged on GitHub Releases with a source archive; if a new version misbehaves,
download an older release and roll back — workspace files are plain files and
never locked in. Rollback steps are in the CHANGELOG.

## FAQ

**How do I stop Cursor, Codex and Claude Code from scattering project files everywhere?**
Give each project one workspace folder and point every AI tool at it. One Project Home creates that unified workspace, auto-files downloads and cloud artifacts into the right project, and keeps an index so tools look files up instead of re-scanning your disk.

**How can I save AI tokens / model quota on file management?**
Filing, indexing, deduplication and search run as deterministic local code with zero model calls. AI tools query the index through the bundled MCP server (22 read-only tools) and get a handful of compact results instead of dumping directory trees into context.

**Is it safe to let AI tools access my files?**
Sensitive files go into a layered vault. The outer zone is shared only with explicit, single-file, time-limited user grants; the inner zone is not exposed through commands or MCP — no file names or paths are returned, and passwords never enter model context through this program's outputs. Honest boundary: an AI with a terminal under the same OS user account is beyond what pure software can block; see SECURITY.md.

**Does it work on Mac and Windows?**
Yes. v0.2.0 ships separate macOS and Windows packages, Python 3.9+ standard library only. Physical Windows hardware and Mac external-drive unplug/replug are not yet verified; see release notes.

**Is One Project Home free and open source?**
Yes, Apache-2.0. Plain folders and plain file names — your files stay readable in Finder/Explorer without the software.
