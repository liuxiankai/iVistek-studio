@echo off
setlocal
set "deployment_side=server"
if not exist "%~dp0..\server\.venv\Scripts\python.exe" set "deployment_side=station"
if not exist "%~dp0..\%deployment_side%\.venv\Scripts\python.exe" goto missing
set PYTHONUTF8=1
uv run --project "%~dp0..\%deployment_side%" --no-sync python "%~dp0..\shared\tools\deploy.py" %*
exit /b %errorlevel%
:missing
echo Please install uv and the selected side's locked dependencies first.
exit /b 1
