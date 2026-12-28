# 桌面端(Mac / Windows 应用)

网页端继续保留;桌面端把同一套界面装进原生窗口,官网可直接下载双击打开。

## 架构

- `desktop.py`:桌面入口。解析工作区(参数 > `AWM_WORKSPACE` > `~/.one-project-home/desktop.json` > `~/AI-Workspace`),不存在自动初始化;启动现有 `gui.py` 服务(随机端口+令牌),用 pywebview 开原生窗口(Mac WKWebView / Windows WebView2)。未装 pywebview 时退回系统浏览器。
- 核心零依赖不变:`pywebview`、`pyinstaller` 只在打包时用(`requirements-desktop.txt`)。
- `--smoke`:起服务带令牌验接口后退出,打包 CI 用它验成品包。

## 构建

PyInstaller 不能跨系统打包,双系统靠 GitHub Actions(`.github/workflows/desktop.yml`,
手动触发或推 `v*` 标签):Mac 出 `.dmg`,Windows 出 `.zip`(内含 exe 目录),
构建后自动跑成品 `--smoke`,产物上传为 artifact;正式发版时附到 Release,
官网下载按钮链到最新版资产。

本地构建:`pip install -r requirements-desktop.txt && python build-desktop.py`

## 签名(未签名小样的打开方法)

当前小样未签名:Mac 首次右键应用选「打开」;Windows SmartScreen 点
「更多信息 → 仍要运行」。正式签名:Mac 需 Apple Developer 账号($99/年)
Developer ID 签名+公证;Windows 需代码签名证书。 有真实下载量后再投入。
