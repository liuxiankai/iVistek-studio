@echo off
setlocal
set "start_server=1"
set "start_station=1"
set "stop_requested=0"
for %%A in (%*) do (
  if /I "%%~A"=="--server" set "start_station=0"
  if /I "%%~A"=="--station" set "start_server=0"
  if /I "%%~A"=="--stop" set "stop_requested=1"
)
set "runtime_side=server"
set "web_flag=--web"
if "%start_server%"=="0" (
  set "runtime_side=station"
  set "web_flag="
)
cd /d "%~dp0..\%runtime_side%" || exit /b 1
where uv >nul 2>nul || goto missing
if "%stop_requested%"=="1" goto run
echo Preparing locked dependencies...
if "%start_server%"=="1" (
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
)
if "%start_station%"=="1" (
  uv sync --frozen --project "..\station" || goto failed
)
:run
set PYTHONUTF8=1
uv run --frozen --no-sync python ..\shared\tools\dev.py %web_flag% %*
if errorlevel 1 goto failed
exit /b 0
:missing
echo Please install uv first. The server also requires Node.js 22.17+ and pnpm 10.
:failed
echo Startup failed. Check the message above. Press any key to close.
pause >nul
exit /b 1
