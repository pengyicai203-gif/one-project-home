# One Project Home Windows 安装(PowerShell 版,与 install.bat 等价)
# 用法: powershell -ExecutionPolicy Bypass -File installer\install.ps1 [工作区路径]
$ErrorActionPreference = "Stop"
$Src = Split-Path -Parent $PSScriptRoot
$Py = $null
foreach ($c in @("py", "python")) {
  if (Get-Command $c -ErrorAction SilentlyContinue) { $Py = $c; break }
}
if (-not $Py) { Write-Host "没找到 Python。请先装 Python 3.9+ 并勾 Add to PATH: https://www.python.org/downloads/"; exit 1 }
& $Py -c "import sys; raise SystemExit(0 if sys.version_info>=(3,9) else 1)"
if ($LASTEXITCODE -ne 0) { Write-Host "Python 版本太低,需要 3.9+"; exit 1 }
$Dest = Join-Path $env:LOCALAPPDATA "OneProjectHome"
$Ws = if ($args.Count -ge 1) { $args[0] } else { Join-Path $env:USERPROFILE "AI-Workspace" }
New-Item -ItemType Directory -Force $Dest | Out-Null
foreach ($f in @("awm.py","awm_ext.py","awm_mcp.py","awm_tools.py","awm_personal.py","awm_macos.py","awm_space.py", "awm_context.py","awm_snapshot.py","awm_tags.py","gui.py")) {
  Copy-Item (Join-Path $Src $f) $Dest -Force
}
foreach ($d in @("plugins","skills")) {
  $s = Join-Path $Src $d
  if (Test-Path $s) { Copy-Item $s $Dest -Recurse -Force }
}
Set-Content -Encoding ASCII (Join-Path $Dest "awm.bat") "@echo off`r`n$Py `"$Dest\awm.py`" %*"
& (Join-Path $Dest "awm.bat") init $Ws | Out-Null
Write-Host "安装完成。程序:$Dest\awm.bat 工作区:$Ws"
& (Join-Path $Dest "awm.bat") status $Ws
Write-Host "下一步: `"$Dest\awm.bat`" gui `"$Ws`""
