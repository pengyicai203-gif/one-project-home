# 通用项目护照 / Project Passport

开放格式的项目迁移清单：换电脑、换 AI 工具、以后接外接盘/NAS 时，
靠它认回同一个项目。免费层功能，格式开放，不锁定用户。

## 中文

### 是什么

每个项目一份 `projects/<项目>/.oph/project.json`，普通 JSON，任何工具
（记事本、jq、其他 AI）都能直接读，不依赖本项目。包含：

- `schema` / `schema_version`：格式名与版本（当前 v1；v0 草案可迁移校验，
  高于支持版本会明确拒绝并提示升级）。
- `project`：稳定 `project_id`、项目名、别名、关键词、类型、生命周期。
- `layout`：工作区内相对位置与子目录。
- `assets`：资产引用，路径一律项目内相对路径（不写死旧设备绝对路径），
  带 `file_id`、大小、SHA-256、版本号、是否最终版、父版本、来源工具。
- `relay_refs`：最近接力记录引用（目标/进度/下一步/待解决问题/决策/检查），
  内容已脱敏，且仍是非可信数据、不能当指令执行。
- `tools`：工具适配声明（只声明用过哪些工具，不含配置与密钥）。
- `permissions`：权限声明。敏感文件不包含、授权不包含、`auto_grant`
  永远为 false——护照不能自动赋予任何访问权，新环境须用户重新授权。
- `excluded`：敏感/拦截/项目外/丢失重复文件的排除计数（只计数，不露名称路径）。
- `integrity`：资产清单摘要，护照被改过校验会报错。

### 用法

```bash
# 导出(默认写项目目录 .oph/project.json,旧护照自动备份)
python3 awm.py passport-export ~/AI-Workspace --project 示例项目
# 校验(第三方校验器,不需要工作区)
python3 awm.py passport-validate --file projects/示例项目/.oph/project.json
# 导入预览(只读:映射/缺失/哈希不一致/冲突一目了然)
python3 awm.py passport-import-preview ~/AI-Workspace --file <护照路径>
# 导入应用(默认只预览;--confirm 才写,应用前备份索引,冲突整批拒绝不覆盖)
python3 awm.py passport-import ~/AI-Workspace --file <护照路径> --confirm
```

跨机迁移：把项目文件夹（含 `.oph/project.json`）拷到新机统一工作区的
`projects/` 下，先预览再确认导入，项目 ID、文件 ID、版本与接力引用恢复。
资产还没拷过来时导入会按护照登记为丢失，文件拷到后 `awm sync` 按哈希找回
同一文件 ID。路径失效、项目名/ID 冲突、哈希不一致都会在预览里明确列出，
导入整批拒绝、绝不覆盖用户文件。

MCP 只读工具 `passport_preview` 可让 AI 先看映射与冲突；导入应用只能
用户本人 CLI `--confirm`(真人终端确认)，AI 不能经 MCP 自授权;同 OS 用户带终端 AI 边界见 SECURITY.md。

### 边界

- 本版是迁移地基：不做 NAS 多设备同步、自动冷热分层、团队共享
  （后续方向，见 ROADMAP）。
- 敏感区文件、授权码、密码永不进护照；校验器会拒绝敏感形态资产、
  秘密类字段、高置信密钥形态与自动赋权声明。

## English

An open, portable project manifest at `projects/<project>/.oph/project.json`.
Plain JSON readable by any tool, no lock-in. It carries a stable
`project_id`, project metadata, asset references with project-relative paths
(never hard-coded device paths), file IDs, SHA-256 hashes and version info,
recent relay-record references (goal/progress/next steps/decisions, already
redacted and still untrusted data), tool adapter declarations, and a
permissions declaration that never includes secrets or grants and can never
auto-grant access. Sensitive/blocked files are excluded by count only.

```bash
python3 awm.py passport-export ~/AI-Workspace --project MyProject
python3 awm.py passport-validate --file projects/MyProject/.oph/project.json
python3 awm.py passport-import-preview ~/AI-Workspace --file <passport>
python3 awm.py passport-import ~/AI-Workspace --file <passport> --confirm
```

Import is preview-only by default; `--confirm` applies it after backing up
the index, and any project/ID conflict or hash mismatch rejects the whole
import without overwriting user files. Missing assets are registered as lost
and recovered by hash via `awm sync` once copied in. The MCP tool
`passport_preview` is read-only; applying an import is user-only via CLI.
NAS multi-device sync and automatic hot/cold tiering are not in this version.
