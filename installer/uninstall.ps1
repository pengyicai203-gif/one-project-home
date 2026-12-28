# One Project Home Windows 卸载(PowerShell 版;uninstall.bat 委托到本脚本)
# 先停开机自启守护并删服务注册,再删程序目录、用户 PATH 项、桌面快捷方式。
# 默认保留工作区数据并明说位置;删工作区必须显式 -DeleteWorkspace 且二次确认输入 YES。
# 用法: powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-DeleteWorkspace] [工作区路径]
# 环境变量覆盖(供测试):AWM_HOME AWM_DESKTOP_DIR AWM_WORKSPACE
# 非交互删工作区还须 AWM_CONFIRM_DELETE_WORKSPACE=YES,否则拒绝(什么都不删)。
param(
  [Parameter(Position = 0)][string]$Workspace,
  [switch]$DeleteWorkspace
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Say($msg) { Write-Host $msg }
function Warn($msg) { Write-Host "警告:$msg" }
function Die($msg) { Write-Host "卸载失败:$msg"; exit 1 }
function Get-FullPath([string]$p) {
  if ($p.StartsWith("~\") -or $p -eq "~") { $p = Join-Path $env:USERPROFILE $p.Substring(1).TrimStart("\") }
  $p = [Environment]::ExpandEnvironmentVariables($p)
  return [IO.Path]::GetFullPath($p).TrimEnd("\")
}
function Test-Inside([string]$child, [string]$parent) {
  $c = (Get-FullPath $child); $par = (Get-FullPath $parent)
  return ($c -ieq $par) -or $c.StartsWith($par + "\", [StringComparison]::OrdinalIgnoreCase)
}

$LocalApp = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $env:USERPROFILE "AppData\Local" }
$Dest = Get-FullPath $(if ($env:AWM_HOME) { $env:AWM_HOME } else { Join-Path $LocalApp "OneProjectHome" })
$HomeDir = Get-FullPath $env:USERPROFILE

# ---- 若本脚本就在将被删的程序目录里,先拷贝到临时目录重执行,保证能跑完 ----
if ($env:OPH_UNINSTALL_REEXEC -ne "1" -and $PSCommandPath -and (Test-Inside $PSCommandPath $Dest)) {
  $tmp = Join-Path $env:TEMP "one-project-home-uninstall-$PID.ps1"
  Copy-Item $PSCommandPath $tmp -Force
  $fwd = @()
  if ($Workspace) { $fwd += @($Workspace) }
  if ($DeleteWorkspace) { $fwd += @("-DeleteWorkspace") }
  $env:OPH_UNINSTALL_REEXEC = "1"
  $hostExe = (Get-Process -Id $PID).Path
  & $hostExe -NoProfile -ExecutionPolicy Bypass -File $tmp @fwd
  exit $LASTEXITCODE
}

# ---- 工作区:参数 > 环境变量 > 安装清单 > 默认 ----
$ManifestWs = ""; $ManifestDesktop = ""
$manifestPath = Join-Path $Dest "install-manifest.json"
if (Test-Path $manifestPath) {
  try {
    $m = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($m.workspace) { $ManifestWs = [string]$m.workspace }
    if ($m.desktop_entry) { $ManifestDesktop = [string]$m.desktop_entry }
  } catch { Warn "安装清单读不了,按默认位置卸载:$manifestPath" }
}
$Ws = Get-FullPath $(if ($Workspace) { $Workspace } elseif ($env:AWM_WORKSPACE) { $env:AWM_WORKSPACE } elseif ($ManifestWs) { $ManifestWs } else { Join-Path $env:USERPROFILE "AI-Workspace" })
$DesktopDefault = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDefault) { $DesktopDefault = Join-Path $env:USERPROFILE "Desktop" }
$Desktop = Get-FullPath $(if ($env:AWM_DESKTOP_DIR) { $env:AWM_DESKTOP_DIR } else { $DesktopDefault })

# ---- 路径安全校验 ----
if ($Dest -ieq [IO.Path]::GetPathRoot($Dest) -or $Dest -ieq $HomeDir) {
  Die "程序目录不能是盘符根目录或用户目录本身,拒绝删除:$Dest"
}
if ($Ws -ieq [IO.Path]::GetPathRoot($Ws) -or $Ws -ieq $HomeDir) {
  Die "工作区不能是盘符根目录或用户目录本身,拒绝操作:$Ws"
}
if ((Test-Inside $Dest $Ws) -or (Test-Inside $Ws $Dest)) {
  Die "程序目录与工作区重叠,拒绝删除:程序=$Dest 工作区=$Ws"
}

# ---- 删工作区的确认门槛:先确认,未确认什么都不删 ----
$interactive = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
if ($DeleteWorkspace) {
  if ($env:AWM_CONFIRM_DELETE_WORKSPACE -eq "YES") {
    # 已显式确认
  } elseif ($interactive) {
    Say "你要求同时删除工作区数据:$Ws"
    $ans = Read-Host "这是不可恢复的删除。确认请输入大写 YES"
    if ($ans -ne "YES") { Die "没有输入 YES,已取消卸载,什么都没有删。" }
  } else {
    Die "非交互删除工作区须同时设置 AWM_CONFIRM_DELETE_WORKSPACE=YES,已拒绝,什么都没有删。"
  }
} elseif ($interactive -and $env:AWM_CONFIRM_UNINSTALL -ne "1") {
  Say "将卸载 One Project Home 程序:$Dest"
  Say "工作区数据会保留:$Ws"
  $ans = Read-Host "确认卸载吗?[y/N]"
  if ($ans -notmatch "^(y|yes|是)$") { Say "已取消,什么都没有删。"; exit 0 }
}

# 若当前目录在程序目录里,先离开。
if (Test-Inside (Get-Location).Path $Dest) { Set-Location $env:USERPROFILE }

# ---- 1) 先停守护删注册(失败警告继续) ----
Say "停止开机自启守护并删除服务注册…"
$PyExe = $null
foreach ($cand in @(@("py", "-3"), @("python"), @("py"))) {
  if (-not (Get-Command $cand[0] -ErrorAction SilentlyContinue)) { continue }
  $candArgs = @("-c", 'import sys; print(sys.executable)')
  if ($cand.Count -gt 1) { $candArgs = @($cand[1]) + $candArgs }
  $out = & $cand[0] @candArgs 2>$null
  if ($LASTEXITCODE -eq 0 -and $out) { $PyExe = ([string]@($out)[0]).Trim(); break }
}
if ($PyExe -and (Test-Path (Join-Path $Dest "awm.py"))) {
  & $PyExe (Join-Path $Dest "awm.py") service-uninstall $Ws
  if ($LASTEXITCODE -ne 0) { Warn "停守护失败(见上方输出),继续卸载程序;若守护还在,可稍后手动处理。" }
} else {
  Warn "找不到已装程序或 Python,跳过停守护(若之前开过守护,请确认它已停止)。"
}

# ---- 2) 桌面快捷方式 ----
foreach ($entry in @($ManifestDesktop, (Join-Path $Desktop "One Project Home.lnk"))) {
  if ($entry -and (Test-Path $entry)) {
    try { Remove-Item $entry -Force; Say "已删桌面快捷方式:$entry" }
    catch { Warn "删桌面快捷方式失败:$entry" }
  }
}

# ---- 3) 用户 PATH 项 ----
try {
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  if ($userPath) {
    $entries = @($userPath -split ";" | Where-Object { $_ -ne "" })
    $kept = @($entries | Where-Object {
      try { (Get-FullPath $_) -ine $Dest } catch { $true }
    })
    if ($kept.Count -ne $entries.Count) {
      [Environment]::SetEnvironmentVariable("Path", ($kept -join ";"), "User")
      Say "已从用户 PATH 删除程序目录(新开终端生效):$Dest"
    }
  }
} catch { Warn "清理用户 PATH 失败,可手动从用户 PATH 里删掉:$Dest" }

# ---- 4) 程序目录与上一版备份(启动器 awm.bat 在程序目录里,一并删除) ----
if (Test-Path $Dest) {
  try {
    Remove-Item $Dest -Recurse -Force
    Say "已删程序目录:$Dest"
  } catch {
    Die "删程序目录失败:$Dest(可能有文件被占用,关掉图形界面/守护后重试);工作区未动:$Ws"
  }
} else {
  Say "程序目录不存在(可能已卸载):$Dest"
}
$Prev = "$Dest.previous"
if (Test-Path $Prev) {
  try { Remove-Item $Prev -Recurse -Force; Say "已删上一版备份:$Prev" }
  catch { Warn "删上一版备份失败:$Prev" }
}

# ---- 5) 工作区:默认保留 ----
if ($DeleteWorkspace) {
  if (Test-Path $Ws) {
    try { Remove-Item $Ws -Recurse -Force; Say "已按你的确认删除工作区:$Ws" }
    catch { Die "删工作区失败:$Ws" }
  } else { Say "工作区不存在,无需删除:$Ws" }
} else {
  Say "工作区数据已保留:$Ws"
  Say "以后重装 One Project Home 还能继续用这个工作区;确定不要了再手动删这个目录。"
}

Say "卸载完成。新开终端后 awm 命令即消失。"
exit 0
