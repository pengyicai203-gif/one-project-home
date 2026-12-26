# 下载来源登记接口说明(免费层)

随机名文件(`asset_8842.mp4`)光看文件名判断不了归属。来源登记把
「从哪下载的」记进索引,归档时带上来源,并可用项目提示或下载所在
页面标题/URL 关键词直接归对。

## 索引字段

`files` 表新增:`source_url` / `source_platform` / `source_task` /
`source_page_title` / `source_page_url`。
待匹配表 `source_pending`(含 `page_title` / `page_url`):文件还没
归档时先按文件名挂着,下次 `ingest` 归档时自动写入索引并标记已匹配。
`search --json` 结果带 `source_platform` / `source_url`;
`awm sources --json` 带页面标题/URL 与项目提示。

## 项目推断(无显式提示时)

登记时没有 `--project`/`project_hint`,本地程序按页面标题(权重 3)、
页面/下载 URL(权重 2,先百分号解码)、任务标识(权重 1)命中项目
名/别名/关键词打分:**唯一最高分才推断为项目提示;并列或零分不硬归**,
文件 ingest 时仍可能进待归类。ingest 打分时标题/URL 命中也加分,
旧待匹配记录(无提示)同样生效。显式项目提示权重最高(+10)。

## 三条登记路径

1. **浏览器插件自动登记**:插件申请 `downloads` + `storage` + `tabs`
   权限(`tabs` 只为读下载所在页面的标题与网址推断项目,不读页面
   内容;只有 `activeTab` 时下载时未点 popup 读不到标题/网址,
   第十批实机复现),
   下载完成(`downloads.onChanged` state=complete)时找下载所在页面
   (优先 referrer/下载 URL 同域名标签页,其次活动页),经 Native
   Messaging 发 `{action:"register_source", filename, url, platform,
   task, project_hint, page_title, page_url}` 给本地程序。只登记
   元信息,不读文件内容,不上传。**失败不静默**:结果记插件 storage,
   popup 显示最近一次登记成功(及推断项目)/失败原因;本地程序侧
   **只在失败时**写工作区 `.index/native-host.log`(权限 600,只记
   动作/错误类型,不记授权码/字段值),成功不写该日志,文件不存在
   是正常现象。
2. **手动登记待归档文件**:
   `awm register-source <工作区> --filename asset_8842.mp4 --url https://example.com/x --project 阿福`
   (`--platform` 空则从 URL 域名推;`--project` 是归档项目提示,加分归对;
   也可只给 `--page-title "麒麟崽阿福素材" --page-url ...` 靠标题推断)
3. **给已索引文件补登记**:
   `awm register-source <工作区> --file <文件ID> --url ... --platform 即梦 --task <任务ID>`

查看:`awm sources <工作区> [--json]`(已登记 + 待匹配)。
云端产物(即梦/豆包等)下载到系统下载目录后走同一路径;平台名填
生成平台,任务 ID 填云端任务标识,方便日后溯源。敏感文件不登记来源。

## native host 导入路径(第九批修复)

`awm_native_host.py` 加载原型根目录的 `awm.py`/`awm_ext.py`:原型根
来源优先级为环境变量 `AWM_HOME` > 配置文件
`awm_native_host.config.json` 的 `awm_home` > `AWM_PY` 父目录 >
相对路径推导;找到后加入 `sys.path`。`install_native_host.py` 写配置
时自动带 `awm_home`,包装脚本同时设 `AWM_HOME`。此前只加载 `awm.py`、
原型根不在 `sys.path`,`register_source` 里 `import awm_ext` 失败且
被插件静默吞掉——已修复并加回归用例。
