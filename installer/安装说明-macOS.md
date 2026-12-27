# One Project Home — macOS 版安装说明

适用:macOS(APFS 磁盘)。与 Windows 版同一核心代码,只是安装入口和路径规则按 Mac。

## 安装
1. 需要 Python 3.9+(Mac 一般自带 `python3`,没有就从 python.org 装)。
2. 解压后双击 `installer/双击安装.command`;第一次被拦就右键→打开。
   终端用户也可以运行 `./installer/install.sh`。
3. 只装到当前用户目录 `~/.local/share/one-project-home`,命令在 `~/.local/bin/awm`,
   不需要管理员密码,不联网,不上传文件。
4. 默认工作区 `~/AI-Workspace`,安装时可带参数改路径。

## Mac 路径与磁盘注意
- 外接盘在 `/Volumes/<卷名>/`,登记外接盘时认卷标+标记文件,改挂载名能认回。
- APFS 默认大小写不敏感、允许多数字符;但分类命名统一按最严规则清洗
  (避开 Windows 保留名和非法字符),保证文件搬到 Windows/移动盘不改名失败。
- iCloud 占位文件(未下载到本地)不会被强行拉取分类,先在访达里下载再跑。
- 桌面/下载/文稿在 `~/Desktop`、`~/Downloads`、`~/Documents`,整盘扫描须你明确授权范围。

## 验证状态
Mac 已实机验证:接力(Codex→Cursor)、项目护照迁移、递归归档 16 文件。
真实外接盘拔插验证进行中,通过前不宣称外接盘全流程实机过关。

## 卸载
删程序目录和 `awm` 命令即可,工作区是普通文件夹不会被删。
