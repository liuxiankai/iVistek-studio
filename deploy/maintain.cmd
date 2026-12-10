@echo off
setlocal
if not exist "%~dp0..\server\.venv\Scripts\python.exe" goto missing
where uv >nul 2>nul || goto missing
set PYTHONUTF8=1
uv run --project "%~dp0..\server" --no-sync python "%~dp0..\shared\tools\maintain.py" %*
exit /b %errorlevel%
:missing
echo Please install uv and the selected side's locked dependencies first.
exit /b 1
