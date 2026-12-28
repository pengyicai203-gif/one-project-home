@echo off
chcp 65001 >nul
setlocal
rem One Project Home Windows install entry.
rem Real logic lives in install.ps1 next to this file (staging/verify/switch,
rem PATH, desktop shortcut via WScript.Shell, service, manifest).
rem Batch quoting for paths with spaces/Chinese is unreliable, so this
rem file only delegates and propagates the exit code. Both files ship
rem together in the Windows package; keep them side by side.
set "PS1=%~dp0install.ps1"
if not exist "%PS1%" (
  echo install.ps1 not found next to install.bat. Please re-download the full package.
  if not "%AWM_NO_PAUSE%"=="1" pause
  exit /b 1
)
where powershell >nul 2>nul
if %ERRORLEVEL%==0 (set "PSH=powershell") else (set "PSH=pwsh")
"%PSH%" -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "RC=%ERRORLEVEL%"
if not "%AWM_NO_PAUSE%"=="1" pause
exit /b %RC%
