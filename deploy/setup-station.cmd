@echo off
setlocal
cd /d "%~dp0..\station" || exit /b 1
where uv >nul 2>nul || goto missing
uv sync --frozen || goto failed
set PYTHONUTF8=1
uv run --no-sync python -m ivistek_station.setup.web --config ..\deploy\station.toml %*
if errorlevel 1 goto failed
exit /b 0
:missing
echo Please install uv first.
:failed
echo Station setup failed. Check the message above. Press any key to close.
pause >nul
exit /b 1
