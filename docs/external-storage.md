# 单外接盘自动管理 / Single External Drive

免费层功能。用户只设定一次规则，程序自动把长期不用或大文件移到一块
外接盘、按条件拉回本机并汇报；手动命令只作兜底。NAS 多设备同步与
自动冷热分层不在本版。

## 中文

### 一次设定，之后自动

```bash
# 1. 登记外接盘(写设备标记,换挂载路径后可认回同一块盘)
python3 awm.py storage-register ~/AI-Workspace --label 移动硬盘 --path /Volumes/移动硬盘
# 2. 一次设定规则:90天不用且>=100MB自动移出;最近7天更新过的自动拉回
python3 awm.py storage-auto-config ~/AI-Workspace --device 移动硬盘 \
  --idle-days 90 --min-size-mb 100 --pull-idle-days 7
# 3. 自动执行(可放定时任务;也可先 --dry-run 看计划)
python3 awm.py storage-auto-run ~/AI-Workspace
```

规则可限定项目（`--projects`）、排除项目（`--exclude-projects`）、
指定自动拉回项目（`--pull-projects`）、自动拉回大小上限
（`--pull-max-size-mb`）与单批文件数/容量上限。自动执行前校验设备
在线与标记、目标空间、源文件哈希；冲突、敏感、离线、空间不足整批
停下汇报，不误删、不覆盖。敏感/拦截文件永不自动或手动移动。

暂停/恢复/撤销：

```bash
python3 awm.py storage-auto-status ~/AI-Workspace
python3 awm.py storage-auto-pause ~/AI-Workspace
python3 awm.py storage-auto-resume ~/AI-Workspace
python3 awm.py storage-undo ~/AI-Workspace   # 撤销最近一批移动
```

### 位置、离线与护照

`storage-list [--project 项目]` 看设备在线状态与资产在本机还是外接盘。
外接资产在索引中保留本机规范路径并登记设备 ID/卷标/外接相对路径；
项目护照资产带 `storage` 引用（不写死挂载绝对路径）。移动/拉回后
护照自动更新。外接盘离线时路径暂时失效，但索引与护照保留、`sync`
不标丢失；插回后下次自动执行或手动拉回。

移动采用复制到临时文件、SHA-256 校验、原子落位，全部成功后才删
源文件；执行前备份索引与护照，失败回滚文件与索引。

### 手动兜底

```bash
python3 awm.py storage-move-preview ~/AI-Workspace --project 示例项目
python3 awm.py storage-move ~/AI-Workspace --project 示例项目 --confirm
python3 awm.py storage-pull-preview ~/AI-Workspace --project 示例项目
python3 awm.py storage-pull ~/AI-Workspace --project 示例项目 --confirm
```

默认只预览，`--confirm` 才执行；`--file` 可指定单个文件。MCP 只读
工具 `storage_list` 让 AI 查位置与离线状态，AI 不能擅自移动文件。

### 边界

- 本版只管一块外接盘的自动规则；NAS 多设备同步、自动冷热分层、
  团队共享不在本版。
- 真实外接盘拔插、不同文件系统与 Windows 盘符变化未实机验证；
  模拟盘在线/离线/冲突/回滚已自动化测试。

## English

Free-tier single-external-drive automation. Register the drive once and
set rules once (idle days, minimum size, included/excluded projects,
pull-back projects/recency/size cap, batch limits); `storage-auto-run`
then moves and pulls back assets automatically and reports results.
Manual `storage-move` / `storage-pull` remain as fallback and are
preview-only without `--confirm`. Before moving, the program checks
device identity/online state, free space and SHA-256 hashes; conflicts,
sensitive files, offline drives or insufficient space stop the batch
without deleting or overwriting. Sensitive/blocked files never move.
Asset locations and passport `storage` references are updated after each
move; offline assets keep their index/passport entries and are not marked
lost by `sync`. Pause/resume/undo are available. NAS multi-device sync
and automatic hot/cold tiering are not in this version.
