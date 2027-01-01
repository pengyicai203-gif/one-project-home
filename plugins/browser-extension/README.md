# 浏览器插件:AWM 填充助手(Chrome / Edge / Firefox)

在浏览器里帮用户填隐私信息:邮箱、电话、姓名、出生日期、性别、地址,
以及登录密码。信息存在敏感工作区**外区**的个人信息档案(`profile.json`)里,
只存一份。两种填充入口:AI 经 MCP `request_browser_fill` 发起代填请求
(只含站点/字段名/用途/工具,不含值),用户在 popup 核对后点确认才批准填充;
或用户本人生成一次性授权码手动粘贴。插件凭已批准请求/授权码经本地程序取
被授权字段填进页面。AI 不能批准自己的请求,也永远看不到密码。

密码只经本地通道进页面表单:**不显示在 popup、不进 AI 上下文、不写日志、
不保存**。AI 工具全程看不到密码,也不需要用户复制粘贴。

## 组成

| 文件 | 做什么 |
|---|---|
| `manifest.json` | Chrome MV3 清单(Edge 同一份,Chromium 系通用) |
| `manifest.firefox.json` | Firefox 变体(差异见下) |
| `popup.html` / `popup.js` | 显示当前站点、AI 待确认请求列表与待填字段名(密码只显示 ••••••),用户确认/拒绝 |
| `background.js` | 转发:向本地程序校验/取字段,注入页面,只回字段名 |
| `content.js` | 用户确认后才注入当前页面,按 autocomplete/type/name 识别输入框并填充 |
| `native-host/awm_native_host.py` | 本地程序:Native Messaging 通信,校验授权/已批准请求、站点匹配,一次性交付字段 |
| `native-host/install_native_host.py` | 把本地程序注册到浏览器(写 host manifest,Windows 写注册表) |
| `test_native_host.py` | 自动化测试,不动真实浏览器 |

权限最小化:只申请 `activeTab`(点插件时才拿到当前标签页)、
`scripting`(确认后注入填充脚本)、`nativeMessaging`(连本地程序)、
`downloads`(下载完成登记来源)、`storage`(记最近一次来源登记结果
供 popup 显示)、`tabs`(下载完成时读取下载所在页面的标题与网址,
供本地程序按标题/网址关键词推断随机名文件属于哪个项目;只读标题与
网址这两个字段,不读页面内容、不注入脚本。没有 `tabs` 时下载时
还没点开 popup,`activeTab` 未生效,标题/网址读不到为空,推断失效
——已复现)。不申请全站常驻读取,不监听键盘,不联网。

下载来源登记:下载完成时插件把文件名、来源 URL/平台、所在页面
标题/URL 经本地程序登记进索引;随机名文件 ingest 时靠页面标题/URL
关键词唯一命中项目归对(并列不硬归)。登记失败不静默:popup 顶部
显示最近一次登记成功(及推断项目)/失败原因;本地程序侧**只在失败
时**写工作区 `.index/native-host.log`(权限 600,只记动作/错误类型),
成功不写该日志——没这个文件是正常现象,不代表登记没发生,成功与否
看 popup 最近登记状态与 `awm sources`。

## 使用流程

1. 个人信息档案放外区(只做一次)。**档案文件必须命名为 `profile.json`**:
   代填流程只认外区名为 `profile.json` 的档案,`vault-put` 进去若叫别的名字
   (如 `fake-profile.json`)须先改名为 `profile.json` 并同步索引,再做授权。

   ```bash
   awm vault-put <工作区> profile.json --zone outer
   ```

   `profile.json` 结构示例(值换成你自己的,不要发给任何 AI):

   ```json
   {"profile": {"email": "you@example.com", "phone": "138...",
     "name": "...", "birth_date": "1990-01-01", "gender": "...",
     "accounts": {"某平台": {"password": "..."}}}}
   ```

2. AI 发起代填(推荐):AI 工具经 MCP 调用
   `request_browser_fill(site, fields, purpose, tool)` 只登记请求
   (不含任何字段值),然后提示你打开目标网站。点插件图标,popup
   「待确认请求」里核对站点/字段名/用途/发起工具,点「确认填充到当前页面」
   才批准并填充;不想填点「拒绝」。当前站点与请求不一致时确认按钮禁用。
   也可以用 CLI 管理:`awm requests <工作区>` 看列表,
   `awm approve <工作区> <请求ID>` 批准,`awm reject <工作区> <请求ID>` 拒绝。
   AI 只能用 `fill_request_status` 查状态,只见字段名不见值,
   不能批准自己的请求。
3. 或手动授权:要在某网站填表/登录时,用户本人生成一次性授权(字段级、绑站点、限时):

   ```bash
   awm grant <工作区> --file profile.json --tool browser-extension \
     --fields email,accounts.某平台.password \
     --purpose 登录某平台 --site example.com
   ```

   只授权本次需要的字段。**工具名固定写 `browser-extension`**:
   插件 native host 校验授权时只认这个值,写 `browser-fill` 会被拒
   (`browser-fill` 是密码交付通道名,不是授权工具名)。
   **含密码字段的授权必须带 `--site` 绑定站点**:`--site` 写目标网站域名
   (本地测试用 `--site 127.0.0.1`),当前页面域名不一致会拒绝,
   popup 确认按钮禁用、服务端也会兜底拒绝。

4. 本地测试本地测试登录页时**必须用 http 本地服务打开**:插件只接受 http/https
   站点,`file://` 打开的页面会被站点校验拒绝。用
   `python3 -m http.server <端口> --bind 127.0.0.1` 在页面目录起服务,
   浏览器打开 `http://127.0.0.1:<端口>/login.html`,授权 `--site` 写
   `127.0.0.1`;测完停服务释放端口。
5. 手动授权时:打开目标网站登录/注册页,点插件图标,粘贴授权码 →
   「查看将填哪些字段」(只显示字段名,密码 ••••••)→
   核对站点和字段 →「确认填充到当前页面」。
6. 核对页面填好的内容再提交。验证码、人机验证仍需本人完成。
   请求/授权用一次即失效;填错页面/换站点要重新发起请求或生成授权码。

## 安装

前置:已有统一工作区并 `awm init` 过;电脑能运行 Python 3
(macOS/Linux `python3`,Windows `py` 或 `python`)。

### Chrome(开发者模式加载)

1. 打开 `chrome://extensions`,右上角打开「开发者模式」。
2. 「加载已解压的扩展程序」,选本目录 `plugins/browser-extension/`。
3. 复制扩展卡片上的 ID(一串字母),注册本地程序:

   ```bash
   python3 native-host/install_native_host.py \
     --root <统一工作区绝对路径> --browser chrome --extension-id <刚复制的ID>
   ```

4. 重启 Chrome,打开任意登录页点插件图标试填。

### Edge

同一份代码:打开 `edge://extensions`,打开「开发人员模式」,
「加载解压缩的扩展」选本目录;复制 ID 后注册时 `--browser edge`。

### Firefox(临时加载)

Firefox 与 Chrome 的差异:`background` 用 `scripts`(事件页)而不是
`service_worker`;host manifest 用 `allowed_extensions`(填插件 ID)
而不是 `allowed_origins`;插件 ID 写在 manifest 的
`browser_specific_settings.gecko.id`。

1. 把 `manifest.firefox.json` 复制为本目录的 `manifest.json`
   (先备份 Chrome 版),或单独复制一份目录改名。
2. 打开 `about:debugging#/runtime/this-firefox` →「临时载入附加组件」,
   选本目录的 `manifest.json`。临时加载重启浏览器后失效,正式分发需签名。
3. 注册本地程序(插件 ID 用 `manifest.firefox.json` 里的 gecko.id):

   ```bash
   python3 native-host/install_native_host.py \
     --root <统一工作区绝对路径> --browser firefox \
     --extension-id awm-fill@example.invalid
   ```

### 本地程序注册位置(install 脚本自动写,排查时看这里)

| 系统 | Chrome | Edge | Firefox |
|---|---|---|---|
| macOS | `~/Library/Application Support/Google/Chrome/NativeMessagingHosts/` | `~/Library/Application Support/Microsoft Edge/NativeMessagingHosts/` | `~/Library/Application Support/Mozilla/NativeMessagingHosts/` |
| Linux | `~/.config/google-chrome/NativeMessagingHosts/` | `~/.config/microsoft-edge/NativeMessagingHosts/` | `~/.mozilla/native-messaging-hosts/` |
| Windows | 注册表 `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.awm.workspace_manager` | 注册表 `HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.awm.workspace_manager` | 注册表 `HKCU\Software\Mozilla\NativeMessagingHosts\com.awm.workspace_manager` |

manifest 文件名都是 `com.awm.workspace_manager.json`,内容指向启动包装脚本
(`awm-native-host.sh` / `.bat`)。工作区路径存在
`native-host/awm_native_host.config.json`(只有路径,没有密钥)。

连不上本地程序时:确认已运行 install 脚本、插件 ID 没填错、
重启过浏览器;Windows 确认 `py` 命令可用。

## 安全边界

- 授权只能用户本人用 `awm grant` 生成(须真人终端确认),插件和 AI 都不能经 MCP/弹窗自授权;代填只允许 https 页面,弹窗显示完整域名+路径请核对;
  AI 发起的代填请求只能用户在 popup 点击或 CLI `approve` 批准,
  MCP 里没有批准工具,AI 不能批准自己的请求。
- 字段级授权/请求:只填被授权/被请求字段;绑站点:域名不一致拒绝(本地程序和
  content script 各核对一次);限时、一次性,用后失效;未批准的请求取不到字段。
- popup 只显示字段名;字段值只在 background 内存短暂停留并注入页面,
  不回传 popup、不写 storage、不打日志;审计只记字段名/站点/用途。
- 插件不读页面已有内容(下载登记只读下载所在页面的标题与网址推断项目,
  不读正文)、不监听键盘、不联网;填充脚本只在用户点确认后注入当前标签页。
- 档案文件在外区靠目录 700/文件 600 隔离,不是加密;重要密码仍建议
  放密码管理器。外区敏感档案应加密存储。

## 已知限制

- 已验证:manifest 合法 JSON、JS 语法检查、native host 测试
  (授权/已批准请求取字段、未批准拒绝、站点不符拒绝、二次使用拒绝、审计无值)。
- **Chrome 已验证**:
  本地 http 本地测试登录页;开发者模式加载未打包扩展无报错且无需重启 Chrome,
  AI 经 MCP 发起请求、popup 用户确认后邮箱/密码填入(只核对长度),
  状态回查只回字段名、二次使用被拒、域名不符 popup 禁用且服务端拒绝,
  审计与工作区(假档案外)无测试密码明文。
  **Edge/Firefox 尚未验证**,可按上面步骤自行测试。
- 跨域 iframe 里的登录框、Shadow DOM 表单可能识别不到,需手动填。
- 验证码、短信码、人机验证、二次验证不代填,由用户本人完成。
- 同一页面多个同类输入框时填第一个可见的;填完务必核对再提交。
