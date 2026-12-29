# One Project Home Windows 一键安装(PowerShell 版;install.bat 委托到本脚本)
# 只装到当前用户目录,不需要管理员,不删除用户数据。
# 用法: powershell -ExecutionPolicy Bypass -File installer\install.ps1 [工作区路径]
# 环境变量覆盖(供测试/高级用户):AWM_HOME 程序目录 AWM_WORKSPACE 工作区
#   AWM_DESKTOP_DIR 桌面目录 AWM_DOWNLOAD_DIR 下载目录
#   AWM_ENABLE_SERVICE=1 开启开机自启守护 / =0 不开启(未设时交互询问,默认是)
param([Parameter(Position = 0)][string]$Workspace)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$CoreFiles = @("awm.py", "awm_ext.py", "awm_mcp.py", "awm_tools.py", "awm_personal.py",
  "awm_macos.py", "awm_space.py", "awm_context.py", "awm_snapshot.py", "awm_tags.py",
  "awm_service.py", "awm_checkpoint.py", "awm_trash.py", "awm_p0.py", "awm_knowledge.py", "awm_capability.py", "awm_audit_light.py", "awm_reliability.py", "awm_policy.py", "awm_v03.py", "awm_v04.py", "awm_v05.py", "awm_v06.py", "awm_planner.py", "planner_scenarios.py", "awm_relay_loop.py", "awm_scheduler.py", "awm_optimize.py", "awm_eval.py", "awm_prompt.py", "awm_pipeline.py", "awm_model.py", "awm_store.py", "awm_contract.py", "gui.py")

function Say($msg) { Write-Host $msg }
function Warn($msg) { Write-Host "警告:$msg" }
function Die($msg) { Write-Host "安装失败:$msg"; exit 1 }

function Get-FullPath([string]$p) {
  if ($p.StartsWith("~\") -or $p -eq "~") { $p = Join-Path $env:USERPROFILE $p.Substring(1).TrimStart("\") }
  $p = [Environment]::ExpandEnvironmentVariables($p)
  return [IO.Path]::GetFullPath($p).TrimEnd("\")
}
function Test-Inside([string]$child, [string]$parent) {
  $c = (Get-FullPath $child); $par = (Get-FullPath $parent)
  return ($c -ieq $par) -or $c.StartsWith($par + "\", [StringComparison]::OrdinalIgnoreCase)
}
function Test-Overlap([string]$a, [string]$b) {
  return (Test-Inside $a $b) -or (Test-Inside $b $a)
}

$Src = Get-FullPath (Split-Path -Parent $PSScriptRoot)

# ---- 检查 Python >= 3.9,并拿到真实解释器路径 ----
$PyExe = $null; $PyVersion = $null
$probe = 'import sys; print(sys.executable); print("%d.%d.%d" % sys.version_info[:3]); raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'
foreach ($cand in @(@("py", "-3"), @("python"), @("py"))) {
  if (-not (Get-Command $cand[0] -ErrorAction SilentlyContinue)) { continue }
  $candArgs = @("-c", $probe)
  if ($cand.Count -gt 1) { $candArgs = @($cand[1]) + $candArgs }
  $out = & $cand[0] @candArgs 2>$null
  if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2) {
    $PyExe = ([string]$out[0]).Trim(); $PyVersion = ([string]$out[1]).Trim(); break
  }
}
if (-not $PyExe) {
  Die "没找到 Python 3.9 或更高版本。请先装并勾选 Add to PATH:https://www.python.org/downloads/"
}

# ---- 位置(环境变量可覆盖) ----
$LocalApp = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $env:USERPROFILE "AppData\Local" }
$Dest = Get-FullPath $(if ($env:AWM_HOME) { $env:AWM_HOME } else { Join-Path $LocalApp "OneProjectHome" })
$Ws = Get-FullPath $(if ($Workspace) { $Workspace } elseif ($env:AWM_WORKSPACE) { $env:AWM_WORKSPACE } else { Join-Path $env:USERPROFILE "AI-Workspace" })
$DesktopDefault = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDefault) { $DesktopDefault = Join-Path $env:USERPROFILE "Desktop" }
$Desktop = Get-FullPath $(if ($env:AWM_DESKTOP_DIR) { $env:AWM_DESKTOP_DIR } else { $DesktopDefault })
$Download = Get-FullPath $(if ($env:AWM_DOWNLOAD_DIR) { $env:AWM_DOWNLOAD_DIR } else { Join-Path $env:USERPROFILE "Downloads" })
$HomeDir = Get-FullPath $env:USERPROFILE

# ---- 路径安全校验 ----
if ($Dest -ieq [IO.Path]::GetPathRoot($Dest) -or $Dest -ieq $HomeDir) {
  Die "程序目录不能是盘符根目录或用户目录本身:$Dest"
}
if ($Ws -ieq [IO.Path]::GetPathRoot($Ws) -or $Ws -ieq $HomeDir) {
  Die "工作区不能是盘符根目录或用户目录本身:$Ws"
}
if (Test-Overlap $Dest $Ws) { Die "程序目录与工作区不能相同或互为父子目录:程序=$Dest 工作区=$Ws" }
if (Test-Overlap $Dest $Src) { Die "程序目录与安装包目录不能重叠,请把安装包解压到别处再装:程序=$Dest 安装包=$Src" }
if (Test-Inside $Desktop $Dest) { Die "桌面目录不能在程序目录里面:$Desktop" }
if (Test-Inside $Download $Dest) { Die "下载目录不能在程序目录里面:$Download" }

# ---- 是否开启开机自启守护(默认是;非交互默认是,失败只警告) ----
$ServiceRequested = $null
switch -Regex ("$($env:AWM_ENABLE_SERVICE)") {
  "^(1|true|yes|y)$" { $ServiceRequested = $true }
  "^(0|false|no|n)$" { $ServiceRequested = $false }
  "^$" {
    if ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected) {
      $ans = Read-Host "开启开机自启后台守护吗?它会监听下载目录自动归档,并常驻图形界面。[Y/n]"
      $ServiceRequested = -not ($ans -match "^(n|no|否)$")
    } else { $ServiceRequested = $true }
  }
  default { Die "AWM_ENABLE_SERVICE 只能是 1 或 0,收到:$($env:AWM_ENABLE_SERVICE)" }
}

# ---- 校验安装包完整性(动旧版本之前先查) ----
foreach ($f in $CoreFiles) {
  if (-not (Test-Path (Join-Path $Src $f) -PathType Leaf)) {
    Die "安装包缺核心文件:$f(请重新下载完整安装包),没有做任何修改。"
  }
}
$HaveUninstall = (Test-Path (Join-Path $Src "installer\uninstall.bat")) -and
                 (Test-Path (Join-Path $Src "installer\uninstall.ps1"))
if (-not $HaveUninstall) { Warn "安装包里没有卸载脚本,装完后卸载入口可能不存在。" }

Say "One Project Home 安装中(Python $PyVersion)…"
Say "程序目录:$Dest"
Say "工作区:$Ws"

$Parent = Split-Path -Parent $Dest
New-Item -ItemType Directory -Force $Parent | Out-Null

# ---- 暂存目录拷贝 + 校验,校验过才切换 ----
$Stage = "$Dest.staging.$PID"
$Prev = "$Dest.previous"
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
try {
  New-Item -ItemType Directory -Force $Stage | Out-Null
  foreach ($f in $CoreFiles) { Copy-Item (Join-Path $Src $f) (Join-Path $Stage $f) }
  foreach ($d in @("plugins", "skills")) {
    $s = Join-Path $Src $d
    if (Test-Path $s -PathType Container) { Copy-Item $s (Join-Path $Stage $d) -Recurse }
  }
  if ($HaveUninstall) {
    Copy-Item (Join-Path $Src "installer\uninstall.bat") (Join-Path $Stage "uninstall.bat")
    Copy-Item (Join-Path $Src "installer\uninstall.ps1") (Join-Path $Stage "uninstall.ps1")
  }
  foreach ($f in $CoreFiles) {
    & $PyExe -m py_compile (Join-Path $Stage $f)
    if ($LASTEXITCODE -ne 0) { throw "核心文件语法校验失败:$f" }
  }
  $cache = Join-Path $Stage "__pycache__"
  if (Test-Path $cache) { Remove-Item $cache -Recurse -Force }
  $verOut = & $PyExe (Join-Path $Stage "awm.py") --version
  if ($LASTEXITCODE -ne 0) { throw "暂存程序 --version 跑不起来:$verOut" }
  $Version = (([string]$verOut) -split "\s+")[-1]
} catch {
  if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force -ErrorAction SilentlyContinue }
  Die "$($_.Exception.Message)(旧版本未动)"
}
Say "暂存校验通过:版本 $Version"

# ---- 切换:旧版留一份备份 .previous,切换失败回滚 ----
$HadDest = Test-Path $Dest
if ($HadDest) {
  if (Test-Path $Prev) { Remove-Item $Prev -Recurse -Force }
  Move-Item $Dest $Prev
}
try {
  Move-Item $Stage $Dest
} catch {
  if ($HadDest -and (Test-Path $Prev)) {
    Move-Item $Prev $Dest
    Warn "切换失败,已回滚到上一版。"
  }
  Die "切换到新版本失败:$($_.Exception.Message)"
}
if ($HadDest) { Say "上一版已备份到:$Prev" }

function Rollback-Install {
  if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force -ErrorAction SilentlyContinue }
  if ($HadDest -and (Test-Path $Prev)) {
    Move-Item $Prev $Dest
    Warn "已回滚到上一版程序。"
  }
}

# ---- 建工作区(已存在不破坏数据,init 可重跑) ----
Say "准备工作区:$Ws"
& $PyExe (Join-Path $Dest "awm.py") init $Ws
if ($LASTEXITCODE -ne 0) {
  Rollback-Install
  Die "建工作区失败,程序已回滚;工作区里已有的数据没有删。"
}

# ---- 启动器 awm.bat(在程序目录里,PATH 加程序目录) ----
$Launcher = Join-Path $Dest "awm.bat"
try {
  $bat = "@echo off`r`nchcp 65001 >nul`r`n`"$PyExe`" `"%~dp0awm.py`" %*`r`n"
  [IO.File]::WriteAllText($Launcher, $bat, (New-Object Text.UTF8Encoding($false)))
} catch { Warn "写启动器失败:$Launcher" }

# ---- 用户 PATH 幂等(已含则不重复加) ----
try {
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  $entries = @()
  if ($userPath) { $entries = @($userPath -split ";" | Where-Object { $_ -ne "" }) }
  $already = $false
  foreach ($e in $entries) {
    try {
      if ((Get-FullPath $e) -ieq $Dest) { $already = $true; break }
    } catch {}
  }
  if (-not $already) {
    $newPath = (@($entries) + @($Dest)) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    Say "已把程序目录加入用户 PATH(新开终端后可直接敲 awm):$Dest"
  } else {
    Say "用户 PATH 已包含程序目录,不重复添加。"
  }
  if (($env:Path -split ";") -notcontains $Dest) { $env:Path = "$env:Path;$Dest" }
} catch { Warn "配置用户 PATH 失败,可直接用启动器全路径:$Launcher" }

# ---- 桌面快捷方式 .lnk(WScript.Shell) ----
$DesktopEntry = Join-Path $Desktop "One Project Home.lnk"
try {
  New-Item -ItemType Directory -Force $Desktop | Out-Null
  $shell = New-Object -ComObject WScript.Shell
  $lnk = $shell.CreateShortcut($DesktopEntry)
  $lnk.TargetPath = $Launcher
  $lnk.Arguments = "gui `"$Ws`""
  $lnk.WorkingDirectory = $Dest
  $lnk.Description = "One Project Home:本地文件管家"
  $lnk.Save()
  Say "桌面入口:$DesktopEntry"
} catch {
  Warn "创建桌面快捷方式失败:$($_.Exception.Message);可用命令打开界面。"
  $DesktopEntry = ""
}

# ---- 自检:status / doctor(失败只警告展示,不回滚) ----
Say "---- 自检 status ----"
& $PyExe (Join-Path $Dest "awm.py") status $Ws
if ($LASTEXITCODE -ne 0) { Warn "status 自检未通过(见上方输出),程序已安装,可稍后重跑:awm status `"$Ws`"" }
Say "---- 自检 doctor ----"
& $PyExe (Join-Path $Dest "awm.py") doctor $Ws
if ($LASTEXITCODE -ne 0) { Warn "doctor 发现问题(见上方输出),程序已安装不回滚;按提示处理后可重跑:awm doctor `"$Ws`"" }

# ---- 开机自启守护 ----
$ServiceEnabled = $false
if ($ServiceRequested) {
  try { New-Item -ItemType Directory -Force $Download | Out-Null } catch { Warn "下载目录创建失败:$Download" }
  Say "开启开机自启守护(监听下载目录:$Download)…"
  & $PyExe (Join-Path $Dest "awm.py") service-install $Ws --download-dir $Download --with-gui --gui-port $(if ($env:AWM_GUI_PORT) { $env:AWM_GUI_PORT } else { 8765 })
  if ($LASTEXITCODE -eq 0) { $ServiceEnabled = $true }
  else {
    Warn "守护开启失败(见上方输出),程序本身已装好不影响使用;修好后可手动开启:awm service-install `"$Ws`" --download-dir `"$Download`" --with-gui"
  }
} else {
  # 用户选否:清掉可能存在的旧守护注册,失败忽略。
  try { & $PyExe (Join-Path $Dest "awm.py") service-uninstall $Ws 2>$null | Out-Null } catch {}
  Say "未开启开机自启守护(之后想开:awm service-install `"$Ws`" --download-dir `"$Download`" --with-gui)"
}

# ---- 安装清单(不含任何令牌/密钥) ----
try {
  $files = @(Get-ChildItem $Dest -Recurse -File | ForEach-Object {
    $_.FullName.Substring($Dest.Length + 1).Replace("\", "/")
  } | Where-Object { $_ -ne "install-manifest.json" })
  $files = @($files + @("install-manifest.json") | Sort-Object)
  $manifest = [ordered]@{
    name = "One Project Home"
    version = $Version
    installed_at = (Get-Date).ToString("yyyy-MM-ddTHH:mm:sszzz")
    program_dir = $Dest
    workspace = $Ws
    download_dir = $Download
    launcher = $Launcher
    desktop_entry = $DesktopEntry
    service_requested = [bool]$ServiceRequested
    service_enabled = [bool]$ServiceEnabled
    files = $files
  }
  $json = $manifest | ConvertTo-Json -Depth 4
  [IO.File]::WriteAllText((Join-Path $Dest "install-manifest.json"), $json + "`n",
    (New-Object Text.UTF8Encoding($false)))
} catch { Warn "写安装清单失败:$Dest\install-manifest.json" }

# ---- 完成页 ----
Say ""
Say "================ 安装完成 ================"
Say "版本:$Version"
Say "程序装在:$Dest"
if ($HadDest) { Say "上一版备份:$Prev(只留一份,下次升级会替换)" }
Say "工作区:$Ws(你的项目和文件都在这里,卸载默认不删)"
Say "下载目录:$Download"
if ($ServiceEnabled) { Say "开机自启守护:已开启(监听下载目录自动归档,图形界面常驻)" }
elseif ($ServiceRequested) { Say "开机自启守护:想开但开启失败,见上方警告;程序可正常手动使用" }
else { Say "开机自启守护:未开启" }
Say "怎么打开界面:"
if ($DesktopEntry) { Say "  双击桌面快捷方式:$DesktopEntry" }
Say "  或在终端运行:`"$Launcher`" gui `"$Ws`""
Say "  新开终端后也可直接敲:awm gui `"$Ws`""
Say "怎么卸载(默认保留工作区数据):"
if ($HaveUninstall) {
  Say "  双击:$Dest\uninstall.bat"
  Say "  或在终端运行:powershell -ExecutionPolicy Bypass -File `"$Dest\uninstall.ps1`""
} else {
  Say "  删除程序目录 $Dest,并从用户 PATH 里删掉该目录、删桌面快捷方式"
}
Say "安装清单:$Dest\install-manifest.json"
exit 0
