@echo off
chcp 65001 >nul
setlocal
set SRC=%~dp0..
where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,9) else 1)" || (echo 需要 Python 3.9+ https://www.python.org/downloads/ & pause & exit /b 1)
set DEST=%LOCALAPPDATA%\OneProjectHome
set WS=%USERPROFILE%\AI-Workspace
if not "%~1"=="" set WS=%~1
mkdir "%DEST%" 2>nul
copy /Y "%SRC%\awm.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_ext.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_mcp.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_tools.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_personal.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_macos.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_space.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_context.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_snapshot.py" "%DEST%\" >nul
copy /Y "%SRC%\awm_tags.py" "%DEST%\" >nul
copy /Y "%SRC%\gui.py" "%DEST%\" >nul
xcopy /E /I /Y "%SRC%\plugins" "%DEST%\plugins" >nul 2>nul
xcopy /E /I /Y "%SRC%\skills" "%DEST%\skills" >nul 2>nul
> "%DEST%\awm.bat" echo @echo off
>> "%DEST%\awm.bat" echo %PY% "%DEST%\awm.py" %%*
"%DEST%\awm.bat" init "%WS%" >nul 2>nul
echo 安装完成。程序:%DEST%\awm.bat 工作区:%WS%
"%DEST%\awm.bat" status "%WS%"
echo 下一步: "%DEST%\awm.bat" gui "%WS%"
pause
