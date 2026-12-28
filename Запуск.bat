@echo off
rem SkyNet Signal: local panel + microphone recording in one double-click.
rem Everything the operator reads is printed by tools\start_office.py in UTF-8,
rem so this file stays ASCII: cmd mangles non-ASCII batch text on some locales.
chcp 65001 >nul
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

"%PY%" tools\start_office.py %*
set "CODE=%ERRORLEVEL%"

if not "%CODE%"=="0" (
  echo.
  echo exit code %CODE%
  pause
)
exit /b %CODE%
