# One Project Home 双版本(Mac / Windows)

同一核心代码,两个发布包。Release 附件分开:
- `one-project-home-<版本>-macos.zip` — Mac 用户下载这个
- `one-project-home-<版本>-windows.zip` — Windows 用户下载这个

## 差异对照
| 项 | macOS 版 | Windows 版 |
|---|---|---|
| 安装入口 | 双击 `双击安装.command` / `install.sh` | 双击 `install.bat` / PowerShell `install.ps1` |
| 程序目录 | `~/.local/share/one-project-home` | `%LOCALAPPDATA%\OneProjectHome` |
| 命令 | `~/.local/bin/awm` | `awm.bat` |
| 默认工作区 | `~/AI-Workspace` | `%USERPROFILE%\AI-Workspace` |
| 外接盘 | `/Volumes/<卷名>`,认卷标+标记 | 盘符会变,认卷标+标记不写死盘符 |
| 磁盘格式 | APFS 大小写不敏感 | NTFS/exFAT 禁非法字符与保留名 |
| 云占位文件 | iCloud 未下载不强拉 | OneDrive 仅云端不强拉 |
| 验证状态 | 接力/护照/递归归档已实机 | 包结构与路径逻辑模拟测试,真机未验证 |

## 命名统一规则
分类文件夹/文件名按最严规则清洗(避 Windows 保留名 `CON/PRN/AUX/NUL/COM1-9/LPT1-9`、
非法字符 `<>:"/\|?*`、尾点尾空格、超长),保证同一工作区在 Mac、Windows、
移动盘之间搬运不改名失败。给人看的名字按用户语言(中文/英文),
索引里存双语别名,AI 中英文都能查。

## 测试矩阵
| 场景 | Mac | Windows |
|---|---|---|
| 安装入口双击 | 实机待复核(.command) | 未真机(.bat/.ps1 模拟) |
| 核心命令/接力/护照 | 实机通过 | 核心同代码,云端回归通过 |
| 递归归档 16 文件 | 实机通过 | 模拟路径测试 |
| 外接盘自动移/拉回 | 真实拔插验证中 | 未真机,模拟离线/在线 |
| 个人文件分类 | 模拟+待实机 | 模拟盘符/保留名/长路径 |
| 桌面/整盘扫描 | 授权范围+系统目录排除 | 同左,系统目录两套都排除 |

## 打包
`python3 build-installer.py --platform mac|windows|all`(默认 all 产出两包)。

## Mac 版图形界面与磁盘空间监控

`awm gui <工作区>` 界面含三个 Mac 入口:

- **磁盘空间(实时)**:本机磁盘、已登记外接盘、`/Volumes` 其他卷的
  总容量/已用/剩余/占比,进度条显示,每 5 秒自动刷新(页面隐藏时暂停)。
  剩余低于 15% 黄色提醒、低于 5% 红色严重提醒,并给出调自动移出规则的
  建议;外接盘离线仍列出并提示插回,不消失、不删索引/护照。
  命令行:`awm macos-disks <工作区> [--warn-free-percent 15]
  [--critical-free-percent 5]`。
- **外接盘自动**:登记外接盘(卷标+挂载路径)、一次设定自动规则
  (多久不用/多大文件/哪些项目/排除/自动拉回/单批上限),预览、立即
  执行、暂停/恢复、撤销最近一批;离线/冲突/敏感/空间不足停下汇报。
- **个人文件分类**:勾选桌面/下载/文稿/整个用户目录、文件夹语言
  (自动/中文/English)、自动分类开关,预览(不移动)/立即分类/撤销。
  整盘扫描不在界面开放,须命令行 `personal-config --scopes disk
  --source <盘根> --authorize-disk` 明确授权。

## 空间分析

界面「空间分析」或 `awm space-analyze <工作区> [--path <额外目录>]
[--min-mb 10]`:大文件排行、重复文件(先按大小分组、只对同大小文件
算 SHA-256 哈希)、可清理缓存建议(`__pycache__`/`node_modules`/
Xcode DerivedData/`~/Library/Caches` 等,只建议不自动删)、项目占用
排行。本地确定性扫描不耗模型;敏感文件跳过不读内容;限深限量截断
如实汇报;系统目录拒绝扫描。

删除:`awm space-trash <工作区> <路径...> [--confirm]`,不加
`--confirm` 只预览;确认后移到废纸篓(可恢复),清单记
`.index/trash-manifest.jsonl`,永不永久删除。系统目录、敏感区、
索引目录、工作区根、符号链接一律拒绝。界面勾选缓存/重复副本后
点「勾选项移到废纸篓」并二次确认才执行。

## 定时自动执行(launchd)

界面「生成 macOS 定时任务」或 `awm macos-launchd <工作区>
--interval-minutes 60` 生成 LaunchAgent plist + 一键安装/卸载脚本到
工作区 `待应用适配/launchd/`(只生成,不擅自写 `~/Library/LaunchAgents`)。
用户双击「一键安装定时任务.command」一次,之后每间隔自动跑
`macos-auto-run`(外接盘自动移/拉回 + 个人文件分类顺序执行,问题发
系统通知),日志落工作区 `.index/launchd-auto.log`。
`awm macos-status/check --notify` 检测 /Volumes 在线状态并可选发通知。

验证边界:卷检测、空间阈值、通知、plist 校验与模板、GUI 接口已模拟
测试(`test_macos.py`),空间分析模拟测试(`test_space.py` 5 项);真实外接盘拔插、launchd 实机安装与系统通知
待 Mac 实机验证。
