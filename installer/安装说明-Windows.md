# One Project Home — Windows 版安装说明

适用:Windows 10/11(NTFS 磁盘)。与 Mac 版同一核心代码,只是安装入口和路径规则按 Windows。

## 安装
1. 需要 Python 3.9+:从 python.org 装,安装时勾选 **Add python.exe to PATH**。
2. 解压后双击 `installer\install.bat`;或在 PowerShell 里运行
   `powershell -ExecutionPolicy Bypass -File installer\install.ps1`。
3. 只装到当前用户目录 `%LOCALAPPDATA%\OneProjectHome`,命令 `awm.bat`,
   不需要管理员权限,不联网,不上传文件。
4. 安装会配置用户 PATH、放桌面快捷方式,并询问是否开启开机自启守护
   (默认是:登录后自动监听下载目录归档带图形界面,计划任务当前用户级、
   免管理员、无黑窗)。默认工作区 `%USERPROFILE%\AI-Workspace`,安装时可带参数改路径,
   建议放非系统盘时用盘符全路径,如 `D:\AI-Workspace`。

## Windows 路径与磁盘注意
- 盘符会变(外接盘今天 E: 明天 F:):登记外接盘认卷标+标记文件,不写死盘符。
- NTFS/exFAT 禁用 `<>:"/\|?*` 和保留名(CON/PRN/AUX/NUL/COM1-9/LPT1-9),
  文件名尾部不能是点或空格;分类命名已统一清洗,Mac 搬过来的文件也不会改名失败。
- 长路径:旧版 Windows 有 260 字符上限,工作区尽量放浅层目录(如 `D:\AI-Workspace`)。
- OneDrive 占位文件(仅云端)不会被强行拉取分类,先在资源管理器里设为始终保留在此设备。
- 桌面/下载/文档在 `%USERPROFILE%\Desktop` 等,整盘扫描须你明确授权范围,
  系统目录 `C:\Windows`、`Program Files` 永不扫描。

## 验证状态(如实)
Windows 版包结构与路径逻辑已在 Linux 云端模拟测试(盘符、保留名、长路径、非法字符),
**尚未 Windows 真机验证**:双击安装、PowerShell 入口、真实 NTFS 外接盘拔插都没实测过。
欢迎 Windows 用户试装后反馈;真机验证通过前不宣称 Windows 全流程过关。

## 卸载
双击 `installer\uninstall.bat`(或 PowerShell `uninstall.ps1`):先停守护
删计划任务,再删程序、用户 PATH 项与桌面快捷方式;默认保留工作区数据
并明说位置,删工作区须显式参数加二次确认。
