# 个人文件自动分类 / Personal File Auto-Classification

项目之外的个人文件(PPT、Excel、报表、简历等)自动归类,免费层。

## 语言适配 + AI 可读

- 文件夹用用户语言命名:`--language zh` 中文(个人文件/电子表格/报表/2026-12),
  `--language en` 英文(Personal Files/Spreadsheets/Reports/2026-12),
  `--language auto` 按系统区域与文件名汉字比例检测,用户随时可改。
- AI 索引始终双语:`个人文件/分类索引.json`(英文版
  `classification-index.json`)带 `folder_zh/folder_en`、中英别名与稳定
  分类代码(`type_code`/`purpose_code`),AI 用中文或英文关键词都能查同一文件。

## 分类体系(本地确定性,不读内容)

只看扩展名、文件名、修改时间、项目关键词,不打开文件内容:

1. 类型:演示文稿/电子表格/文档/PDF/图片/视频/音频/压缩包/数据/其他。
2. 用途:报表/财务/会议/方案/简历/合同/通用(文件名中英关键词)。
3. 时间:文件名日期优先,否则修改时间,按 `YYYY-MM`。
4. 项目关联:文件名命中项目名/别名/关键词时进该项目子目录。

敏感文件名(密码/密钥/backup-codes 等)跳过不移动、不进索引。

## 扫描范围(桌面/下载/文稿/用户目录/整盘)

本地电脑各种文件都可分类,范围一次设定:

- `--scopes desktop,downloads,documents`:桌面、下载、文稿(Mac 与
  Windows 都在用户目录下;Windows OneDrive 重定向时自动认 OneDrive
  下同名目录)。
- `--scopes home`:整个用户目录。
- `--scopes disk --source <盘根> --authorize-disk`:整盘扫描。整盘
  必须用户明确授权范围并指定盘根(Mac 如 `/Volumes/移动硬盘`,
  Windows 如 `D:\`),不猜盘符/卷标,未授权直接拒绝。
- `--source/--sources`:自定义目录,可多个。

排除永不扫:系统目录(Mac `Library/Applications/System`、Windows
`Windows/Program Files/AppData/$Recycle.Bin` 等)、应用包
(`.app` 等)、隐藏文件/目录、缓存与依赖(`node_modules/.cache` 等)、
敏感文件名、工作区自身。限深 `--max-depth`(默认 4)、限量
`--max-files`(默认 5000),截断与跳过目录数在汇报 `scan` 里明说,
不静默。

## Mac / Windows 差异处理

- 路径分隔与卷标/盘符:范围解析按平台,整盘根由用户指定。
- 大小写:APFS/NTFS/exFAT 默认大小写不敏感,冲突按大小写不敏感
  判重改名(`Report.xlsx` 与 `report.xlsx` 不互相覆盖)。
- 文件名:目标名按最严规则清洗——Windows 非法字符 `<>:"/\|?*`、
  保留名(CON/PRN/AUX/NUL/COM1-9/LPT1-9)、尾点尾空格、超长
  (200 字节)统一处理,保证 Mac/Windows/移动盘之间搬运不失败;
  原名保留在索引别名可查。Unicode 规范化为 NFC。
- 符号链接与快捷方式(`.lnk/.url/.webloc/.alias`):跳过不跟随不移动。
- iCloud/OneDrive 占位文件:只看元数据识别(`.icloud`、macOS
  dataless 标记、Windows recall/offline 属性),跳过不打开、不强拉下载。
- 长路径:目标文件名限长;Windows 超长目录路径仍建议工作区放浅层
  目录(如 `C:\AI-Workspace`),本版未做 `\\?\` 前缀,如实标注。

## 用法(规则一次设定,之后自动)

```bash
python3 awm.py personal-config ~/AI-Workspace --language auto --scopes desktop,downloads,documents --auto on
python3 awm.py personal-config ~/AI-Workspace --language zh --source ~/Documents/个人 --auto on
python3 awm.py personal-preview ~/AI-Workspace   # 只读预览,不移动
python3 awm.py personal-run ~/AI-Workspace       # 自动执行并汇报(可放定时任务)
python3 awm.py personal-search ~/AI-Workspace --keyword 报表   # 中英文都行
python3 awm.py personal-search ~/AI-Workspace --keyword Reports
python3 awm.py personal-undo ~/AI-Workspace      # 整批撤销回原处
```

> 版本差异:外接盘验证包 `one-project-home-storage-free-20261228.zip`
> 里的个人分类是单来源版;本页范围扫描版在其后开发,随下一版发布,
> 验证包结论不受影响。

冲突同名改名不覆盖;同哈希重复跳过;单文件失败如实汇报不拖垮整批;
移动后哈希校验,不一致移回。自动未开时 `personal-run` 只预览。

## English summary

Personal files outside projects (slides, spreadsheets, reports) are
auto-classified by type/purpose/month/project using only extension,
filename and mtime — contents are never read, sensitive filenames are
skipped. Folder names follow the user's language (zh/en/auto-detect),
while the AI index always carries bilingual aliases and stable category
codes, so AI tools can find files by Chinese or English keywords.
Set the rule once (`personal-config`), then `personal-run` executes
automatically; preview is read-only and `personal-undo` rolls back a batch.
Scan scopes cover Desktop/Downloads/Documents/home, and whole-disk only
with explicit user authorization plus a user-specified disk root; system
folders, app bundles, hidden/cache dirs and the workspace itself are
excluded, with depth/file limits reported. macOS/Windows differences are
handled: case-insensitive collision checks, Windows illegal characters
and reserved names sanitized, symlinks/shortcuts skipped, and
iCloud/OneDrive placeholder files detected from metadata only — never
opened or force-downloaded.
