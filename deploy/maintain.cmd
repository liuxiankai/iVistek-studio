@echo off
setlocal
set "maintenance_side=server"
for %%A in (%*) do if /I "%%~A"=="--station" set "maintenance_side=station"
if not exist "%~dp0..\%maintenance_side%\.venv\Scripts\python.exe" set "maintenance_side=station"
if not exist "%~dp0..\%maintenance_side%\.venv\Scripts\python.exe" goto missing
where uv >nul 2>nul || goto missing
set PYTHONUTF8=1
uv run --project "%~dp0..\%maintenance_side%" --no-sync python "%~dp0..\shared\tools\maintain.py" %*
exit /b %errorlevel%
:missing
echo Please install uv and the selected side's locked dependencies first.
exit /b 1
