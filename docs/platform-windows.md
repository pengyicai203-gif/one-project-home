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
