@echo off
setlocal
set "stop_requested=0"
for %%A in (%*) do if /I "%%~A"=="--stop" set "stop_requested=1"
cd /d "%~dp0..\server" || exit /b 1
where uv >nul 2>nul || goto missing
if "%stop_requested%"=="1" goto run
echo Preparing locked dependencies...
where node >nul 2>nul || goto missing
where pnpm >nul 2>nul || goto missing
if /I "%IVISTEK_TRAINING%"=="1" (
  uv sync --frozen --inexact --extra training || goto failed
) else (
  uv sync --frozen --inexact || goto failed
)
if /I "%IVISTEK_INFERENCE%"=="1" (
  uv sync --frozen --inexact --extra inference || goto failed
)
pushd web || goto failed
call pnpm install --frozen-lockfile
if errorlevel 1 (
  popd
  goto failed
)
popd
:run
set PYTHONUTF8=1
uv run --frozen --no-sync python ..\shared\tools\dev.py --web %*
if errorlevel 1 goto failed
exit /b 0
:missing
echo Please install uv first. The server also requires Node.js 22.17+ and pnpm 10.
:failed
echo Startup failed. Check the message above. Press any key to close.
pause >nul
exit /b 1
