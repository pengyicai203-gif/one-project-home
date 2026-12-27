# 测试报告 / Testing

中文摘要:全面测试覆盖性能基准、功能全覆盖、边界、兼容与稳定性(安全对抗测试见
`test_adversarial.py`,另行汇报)。测试中发现 ingest 在文件量大时呈平方级变慢
(1000 文件 45 秒、10000 文件 260 秒未跑完),已定位并修复四处瓶颈,修复后
1000 文件 1.3 秒、10000 文件 14.4 秒;另修复损坏索引直接抛堆栈、Windows
保留名项目名未拦截两处问题。全部 15 个测试文件 + demo 回归通过。

English summary: Full testing covered performance benchmarks, functional
coverage, edge cases, compatibility and stability (adversarial security
tests live in `test_adversarial.py` and are reported separately). Ingest was
found to degrade quadratically (45s for 1,000 files; 10,000 files did not
finish in 260s); four bottlenecks were fixed, bringing ingest to 1.3s /
14.4s. A corrupted index no longer dumps a traceback, and Windows reserved
device names are rejected as project names. All 15 test files plus the demo
pass.

## 性能基准 / Performance (`python3 bench.py`)

合成工作区:5 个项目,小文本文件(每 10 个一个重复内容);大文件组为
2×200MB + 5000 条目 zip。环境:Linux x86_64,Python 3.12.3,共享 CPU,
数字含进程启动开销(约 0.2 秒),仅作量级参考。

Synthetic workspaces: 5 projects, small text files (1 in 10 duplicated);
big-file group is 2×200MB plus a 5,000-entry zip. Linux x86_64,
Python 3.12.3, shared CPU; figures include ~0.2s process startup.

| 操作 Operation | 1000 文件 | 10000 文件 |
|---|---|---|
| init | 0.29s | 0.24s |
| ingest | 1.30s | 14.45s |
| search (--json,5 条) | 0.25s | 0.26s |
| projects | 0.22s | 0.24s |
| status | 0.25s | 0.27s |
| sync | 0.35s | 1.43s |
| doctor | 0.84s | 2.51s |
| dupes | 0.23s | 0.24s |
| MCP search_files | 0.15s | 0.16s |
| 子进程内存峰值 peak RSS | 52MB | 76MB |

- search 返回量:5 条结果 3214 字符 ≈ 863 token(估算:中文 1 字/token、
  英文 4 字符/token);MCP search 2198 字符 ≈ 671 token。文件量 10 倍,
  返回量不变——索引在本地筛,模型只看答案。
  Search payload is constant regardless of workspace size (~863 tokens
  CLI / ~671 tokens MCP for 5 hits).
- 大文件:2×200MB(含 1 份重复)+5000 条目 zip 的 ingest 0.88s
  (哈希流式读取,不整文件进内存);archive-list 0.26s,返回 5003 字符
  ≈1268 token(默认上限 50 条);dupes 0.22s。
  Big files hash in streaming fashion; archive listing is capped.

### 修复的瓶颈 / Bottlenecks fixed

优化前:ingest 200 文件 2.4s、1000 文件 45.1s、10000 文件 260s 未完成。
Before: ingest 2.4s @200, 45.1s @1,000, unfinished @10,000 (260s).

1. `awm_ext.ensure_schema` 每文件每项目重复执行 PRAGMA + commit(fsync),
   改为每连接只执行一次。Schema setup ran (with commit) per file per
   project; now once per connection.
2. ingest 查锁全表扫描 files,改为先扫小 locks 表(CROSS JOIN)。
   Lock check scanned all files; now scans the small locks table first.
3. 版本候选查询全项目扫描,改为 GLOB 前缀走 `(project, name)` 索引
   (ASCII 大小写类保持不分大小写);files 表补 hash/name/project 索引。
   Version-candidate lookup now uses an indexed prefix range.
4. 打分时每项目重读文件内容、逐文件 `Path.resolve()`,改为缓存。
   Scoring re-read file content per project and resolved paths per file;
   both are cached now. sync 同理去掉逐文件 resolve(3.47s→1.43s @10k)。

## 功能与边界 / Functional & edge (`test_edge.py`,25 项)

- 全部 15 个 `test_*.py` + `demo.py` 回归通过(功能、CLI、MCP、GUI、
  模型、工具适配、安全、对抗、边界)。
  All 15 test files plus demo pass.
- 76 个 CLI 命令逐个 `--help` 正常;未知命令/未知参数/不存在目录给
  中文人话错误,不抛堆栈。
- 空工作区、空下载目录:status/projects/search/sync/doctor/dupes/
  installers 全部正常返回。
- 中文/空格/特殊字符(`# $ % &`)/emoji/超长文件名(80+ 汉字)/无扩展名/
  隐藏文件/0 字节/只读文件:ingest 与中文 search 正常。
- 损坏索引、截断索引:修复前抛 traceback;现统一捕获
  `sqlite3.DatabaseError`,给出备份/重建指引(文件不丢,只是索引坏)。
  Corrupted/truncated index now reports a recovery path instead of a
  traceback.

## 兼容 / Compatibility

- `pyproject.toml` 要求 Python ≥3.9;全部源码以 3.9/3.10 语法档
  `ast.parse(feature_version=...)` 检查通过(无 match 语句等新语法)。
  运行时仅在 3.12 实测,3.9–3.11 未实机运行。
  Syntax-checked for 3.9; runtime-verified on 3.12 only.
- 零第三方依赖核实:核心模块只 import 标准库;`cryptography`
  (档案加密)与 `faster_whisper`(转写)为可选依赖,缺失时明确报错/
  降级,不影响其他功能。
  Core is stdlib-only; crypto/transcription are optional.
- Windows 静态审查(未实机):路径全程 `pathlib`,无硬编码 `/` 分隔符
  拼接;目录桥接先试符号链接、失败用 `mklink /J` junction,摘除用
  `rmdir` 不删目标;权限 chmod 在 Windows 为尽量而为(不报错);
  项目名拦截 Windows 保留设备名(CON/PRN/AUX/NUL/COM1-9/LPT1-9,
  含带扩展名)与尾随点/空格——本次测试新增。
  Windows paths reviewed statically, not run on Windows.

## 稳定性 / Stability

- watch:启动后新文件约数秒内自动归档,SIGTERM 正常退出。
- 并发 ingest:两个进程同时归档不同目录(各 60 文件),均成功,
  doctor 健康(sqlite busy_timeout 生效)。
- 进程中断:ingest 400 文件中途 SIGKILL,随后 sync/status 正常,
  重跑 ingest 补完,doctor 无 error(已移动未登记文件由 sync 找回)。
  Kill mid-ingest recovers via sync + re-run.
- 磁盘满:以 RLIMIT_FSIZE 模拟写入上限,同文件系统内 move 为改名
  不触发写入,未真正复现磁盘满;跨盘 move 的磁盘满路径未实测,
  属已知边界。Disk-full on cross-device move is untested.

## 已知边界 / Known limits

- doctor 在 10000 文件约 2.5s(多次全量目录遍历),可接受未优化。
- ingest 输出逐文件一行,10000 文件约 85 万字符;脚本调用建议
  重定向或只看末行汇总。
- Windows、Python 3.9–3.11、跨盘磁盘满未实机验证,如上。
