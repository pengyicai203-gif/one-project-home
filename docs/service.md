# 后台守护服务 / Background service

中文:装上守护后,每次登录电脑它会自动在后台运行,持续监听下载目录、
新文件稳定后自动归档到对应项目;可选同时守护图形界面。全部只装当前
用户级,不需要管理员密码,不联网。

English summary: the background service starts at login, watches your
download folder and auto-files new downloads; optionally it also keeps
the local GUI running. It installs for the current user only (no admin),
never touches the network, and can be removed without deleting your
workspace data.

## 安装与日常命令

```bash
# 安装并启动(登录后自动运行);--with-gui 同时守护图形界面
awm service-install ~/AI-Workspace --download-dir ~/Downloads --with-gui

awm service-status ~/AI-Workspace    # 装没装/跑没跑/监听哪/界面地址/日志在哪
awm service-logs ~/AI-Workspace      # 看日志(自动脱敏,不显示令牌)
awm service-stop ~/AI-Workspace      # 停止(保留开机自启注册)
awm service-start ~/AI-Workspace     # 再启动
awm service-restart ~/AI-Workspace   # 重启
awm service-uninstall ~/AI-Workspace # 卸载:只删注册与配置,不删工作区数据
```

以上命令都支持 `--json`(供脚本/AI 工具调用;JSON 里不含图形界面令牌)。
重复运行 `service-install` 是安全的:先停旧守护再装新的,不会出现两个
守护同时监听同一目录。下载目录不能是工作区本身、保险箱或工作区的
上级目录,会被拒绝。

一键安装脚本(双击安装)默认会询问是否开启守护,选是即自动执行上面的
安装;不想开选否即可,以后随时能用命令补装。

## 各系统怎么实现

| 系统 | 注册方式 | 位置 |
|---|---|---|
| macOS | LaunchAgent + `launchctl bootstrap/bootout` | `~/Library/LaunchAgents/com.oneprojecthome.service.plist` |
| Windows | 计划任务(登录触发,当前用户,免管理员,优先 `pythonw.exe` 无黑窗) | 任务名 `OneProjectHomeService` |
| Linux | systemd 用户单元 | `~/.config/systemd/user/one-project-home.service` |

守护本体以子进程运行 `watch`(必选)与图形界面(可选);子进程崩溃会
按指数退避自动重启(1 秒、2 秒、4 秒……上限 60 秒),不会崩溃刷屏。
配置在工作区 `.index/service.json`,心跳状态在
`.index/service-status.json`,日志在 `.index/logs/`(按大小轮转,
每份上限约 1MB、保留 3 份备份)。

## 图形界面地址与令牌

守护模式下图形界面令牌持久保存在 `.index/gui-token`(仅当前用户可读),
经环境变量传给界面进程,不打印到日志。想打开界面,运行
`awm service-status ~/AI-Workspace`,人类终端输出里有可直接打开的
带令牌地址;不要把这个地址发给别人。`--json` 输出和日志里永远没有
令牌。

## 卸载与数据

`service-uninstall` 只删服务注册、配置与令牌,工作区文件、索引和日志
都保留。想连程序一起卸载,用安装包里的卸载入口
(`installer/双击卸载.command` / `uninstall.sh` / `uninstall.bat` /
`uninstall.ps1`):默认同样保留工作区并明说位置,删工作区必须显式
参数加二次确认,绝不默认删。

## 已知边界

- 监听是标准库轮询(默认每 2 秒),不是系统级文件事件;托盘图标未做,
  状态与日志用上面的命令看。
- Windows 真机、Mac 真机 LaunchAgent 真加载的验证状态见 README 的
  已知限制一节;未验证前不宣称全流程实机过关。
