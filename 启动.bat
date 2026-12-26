@echo off
chcp 65001 >nul
cd /d "%~dp0"
fltmc >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
where pythonw >nul 2>&1
if %errorlevel% eq 0 (
  start "" pythonw "%~dp0app.py"
) else (
  where python >nul 2>&1
  if %errorlevel% eq 0 (
    start "" python "%~dp0app.py"
  ) else (
    echo 未检测到 Python，请先安装 Python 3.10+ 并加入 PATH。
    pause
  )
)
exit /b
