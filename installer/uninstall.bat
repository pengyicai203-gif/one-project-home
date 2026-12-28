@echo off
chcp 65001 >nul
setlocal
rem One Project Home Windows uninstall entry.
rem Real logic lives in uninstall.ps1 (stop service, remove program/PATH/
rem shortcut, keep workspace unless -DeleteWorkspace with YES confirm).
rem This bat may itself live inside the program dir that gets deleted, and
rem cmd reads batch files incrementally, so first copy bat+ps1 to %TEMP%
rem and chain to the temp bat (no CALL: control never returns to the
rem original file, so deleting it mid-run is safe).
rem Usage: uninstall.bat [-DeleteWorkspace] [workspace path]
if "%OPH_UNINSTALL_REEXEC%"=="1" goto run
set "TMPBAT=%TEMP%\one-project-home-uninstall-%RANDOM%%RANDOM%.bat"
set "TMPPS1=%TEMP%\one-project-home-uninstall-%RANDOM%%RANDOM%.ps1"
copy /Y "%~f0" "%TMPBAT%" >nul
if %ERRORLEVEL% neq 0 (
  echo Failed to copy uninstaller to TEMP.
  if not "%AWM_NO_PAUSE%"=="1" pause
  exit /b 1
)
copy /Y "%~dp0uninstall.ps1" "%TMPPS1%" >nul
if %ERRORLEVEL% neq 0 (
  echo uninstall.ps1 not found next to uninstall.bat. Please re-download the full package.
  if not "%AWM_NO_PAUSE%"=="1" pause
  exit /b 1
)
set "OPH_UNINSTALL_PS1=%TMPPS1%"
set "OPH_UNINSTALL_REEXEC=1"
"%TMPBAT%" %*
rem Chained batch: never returns here.
exit /b %ERRORLEVEL%

:run
set "PS1=%OPH_UNINSTALL_PS1%"
if "%PS1%"=="" set "PS1=%~dp0uninstall.ps1"
where powershell >nul 2>nul
if %ERRORLEVEL%==0 (set "PSH=powershell") else (set "PSH=pwsh")
"%PSH%" -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "RC=%ERRORLEVEL%"
if not "%AWM_NO_PAUSE%"=="1" pause
exit /b %RC%
