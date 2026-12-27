# 文件标签与收藏 / Tags & Favorites

免费层。手动/自动标签 + 收藏常用文件,索引双语,AI 中英文都能查。

## 自动标签

`tag-auto [--project 项目]` 按类型(扩展名)/用途(文件名关键词)/项目/
成品状态本地确定性生成,不读文件内容、不耗模型。刷新只重打自动标签,
手动标签永不被覆盖。

## 手动标签

```bash
awm tag-add <工作区> --file 方案.pptx --tag 重要
awm tag-remove <工作区> --file 方案.pptx --tag Important
awm tag-list <工作区>
```

已知词自动补双语别名:报表 = Reports = `report`,重要 = Important =
`important`,待处理 = To Do,成品 = Final,类型与用途词同理。未知词
中英同名。索引存稳定代码 + 中英名。

## 收藏

```bash
awm favorite <工作区> --file 月度报表.xlsx --note 每月看
awm favorite <工作区> --file 月度报表.xlsx --off
awm favorites <工作区>
```

## 搜索

```bash
awm tag-search <工作区> --keyword Reports
awm tag-search <工作区> --keyword 报表 --favorites
```

图形界面「标签与收藏」区可点标签搜索、刷新自动标签、打/去标签、
收藏/取消。MCP 只读工具 `tag_search`(共 22 个工具),打标签与收藏
只能用户 CLI/GUI 操作,AI 不能擅自改。

## 安全边界

敏感文件与受拦截文件永不打标签、永不收藏、永不出现在搜索结果;
对敏感文件打标签/收藏直接拒绝且不暴露名称路径。
