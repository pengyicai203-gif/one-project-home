@echo off
chcp 65001 >nul
rem 在桌面和开始菜单创建 One Project Home 快捷方式(指向同目录桌面版 exe)
set "EXE=%~dp0One Project Home\One Project Home.exe"
if not exist "%EXE%" set "EXE=%~dp0One Project Home.exe"
if not exist "%EXE%" (
  echo 没找到 One Project Home.exe,请把本文件放在桌面版文件夹旁边再运行。
  pause
  exit /b 1
)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\One Project Home.lnk'); $s.TargetPath='%EXE%'; $s.WorkingDirectory=Split-Path '%EXE%'; $s.Save(); $m=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Programs')+'\One Project Home.lnk'); $m.TargetPath='%EXE%'; $m.WorkingDirectory=Split-Path '%EXE%'; $m.Save()"
echo 已创建:桌面快捷方式 + 开始菜单快捷方式。
pause
