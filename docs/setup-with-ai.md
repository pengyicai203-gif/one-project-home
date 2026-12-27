# 让 AI 一次性帮你配置 / Set up with your AI in one prompt

下载解压后，把下面整段复制给你的 AI（Codex / Claude Code / Cursor 等能操作
本地文件的工具），它会按安全流程完成配置。**不是全自动黑盒**：盘点和计划
先给你确认，移动真实项目、改工具真实配置之前必须停下来等你点头。

## 中文提示词（整段复制）

```text
请用我刚下载的 One Project Home 帮我完成一次性配置。先读解压目录里的
README.md 和 docs/setup-with-ai.md，再按下面顺序做，不要跳步：

1. 只读盘点（不移动、不删除、不改配置）：确认 Python 3.9+ 可用；列出我
   现有项目目录候选（名称/路径/文件数/大小，敏感文件只计数不读内容）和
   电脑已安装的 AI 工具。工具检测用 awm tools-detect，旧目录扫描用
   awm import-scan（只扫描出方案，不移动）。
2. 出计划给我确认：统一工作区放哪（如 ~/AI-Workspace）、每个旧项目对应
   哪个项目工作区、每个工具打算怎么接入（改配置/桥接/仅监听）。我没
   确认前不要执行第 3 步以后任何一步。
3. 备份：将要修改的每个工具配置文件先复制备份，告诉我备份路径和恢复
   方法（awm adapt-restore 可恢复 adapt-apply 的合并备份）。
4. 建工作区：awm init 建统一工作区；每项目 awm add-project 建单独项目
   工作区；旧项目优先 awm import-apply 默认复制导入（原文件不动、整批
   可 awm undo），不要用 --mode move，除非我明确同意移动。
5. 接工具：逐工具 awm adapt 生成待应用适配片段到「待应用适配/」，把片段
   内容和目标配置文件给我看；我确认后才用 awm adapt-apply --confirm
   合并（它会先备份）。工具专属项目目录用 awm link-project 桥接到统一
   工作区项目，不要复制出第二份。
6. 自检报告：跑 awm status 和 awm doctor，汇报项目清单、每个工具接入
   方式、备份位置、未完成项和回退方法。

红线：不删除我的文件；不移动真实项目除非我确认；不改真实配置除非我
确认；不读敏感区内容、不把密钥贴进聊天；封闭工具（改不了默认工作路径
的桌面应用）不要承诺改路径，只能桥接目录或监听下载收录，如实告诉我；
拿不准的项目归属列出来问我，不要乱塞。
```

## English prompt (copy the whole block)

```text
Please set up One Project Home for me in one go. First read README.en.md and
docs/setup-with-ai.md in the extracted folder, then follow these steps in
order without skipping:

1. Read-only inventory (move nothing, delete nothing, change no config):
   confirm Python 3.9+; list my existing project folders (name/path/file
   count/size; count sensitive files without reading them) and the AI tools
   installed on this computer. Use `awm tools-detect` for tools and
   `awm import-scan` for old folders (scan and plan only, moves nothing).
2. Show me the plan and wait for my confirmation: where the unified
   workspace goes (e.g. ~/AI-Workspace), which project workspace each old
   project maps to, and how each tool will connect (config change / bridge /
   watch-only). Do not start step 3 before I confirm.
3. Back up every tool config file you will modify; tell me the backup paths
   and how to restore (`awm adapt-restore` restores adapt-apply merges).
4. Create the workspace: `awm init` for the unified workspace,
   `awm add-project` per project; import old projects with
   `awm import-apply` in its default copy mode (originals untouched, whole
   batch undoable via `awm undo`). Never use `--mode move` unless I
   explicitly agree to moving.
5. Connect tools: run `awm adapt` per tool to generate fragments under the
   pending-adapters folder, show me each fragment and its target config;
   only after I confirm, merge with `awm adapt-apply --confirm` (it backs
   up first). Bridge tool-specific project folders with `awm link-project`
   instead of copying a second copy.
6. Self-check report: run `awm status` and `awm doctor`; report the project
   list, how each tool was connected, backup locations, anything unfinished,
   and how to roll back.

Red lines: delete nothing; move no real project without my confirmation;
change no real config without my confirmation; never read the sensitive
vault or paste secrets into chat; for closed tools whose default workspace
path cannot be changed, do not promise to change it — bridge the folder or
watch downloads instead, and say so plainly; ask me about uncertain project
assignments instead of guessing.
```

## 能力边界 / Honest limits

- 能改配置的工具（Codex、Claude Code、Cursor 等）：规则文件 + MCP 片段
  经你确认后合并进真实配置，合并前自动备份，可恢复。
- 封闭桌面工具：内部建项目机制改不了，只能目录桥接（`link-project`）
  或监听下载目录收录（`watch` / `watch-tools`）。不要相信任何「装上就
  全自动统一」的承诺。
- 导入默认复制不移动；移动模式、改真实配置都必须你本人确认。
- Windows、Edge/Firefox、Orca 实机尚未验证（见 CHANGELOG 已知限制）。

- Configurable tools (Codex, Claude Code, Cursor, ...): rule files + MCP
  fragments merge into real configs only after your confirmation, with an
  automatic backup first.
- Closed desktop tools cannot change their internal project mechanism:
  bridge folders (`link-project`) or watch downloads (`watch` /
  `watch-tools`) instead.
- Import copies by default; move mode and real-config changes always need
  your explicit confirmation.
- Windows, Edge/Firefox and Orca on real hardware are not yet validated
  (see CHANGELOG).
