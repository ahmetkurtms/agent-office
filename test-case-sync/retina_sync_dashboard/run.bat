@echo off
rem Allure <-> RETINA Sync Dashboard - double-click to start.
rem Requires Python 3.10+ (python.org or Microsoft Store). No packages to install.
setlocal
cd /d "%~dp0.."

set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY (
	where python >nul 2>nul && python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
	echo Python 3.10 or newer was not found.
	echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^) and run this again.
	pause
	exit /b 1
)

echo Starting dashboard with %PY% ... close this window or press Ctrl+C to stop.
%PY% -m retina_sync_dashboard --open %*
if errorlevel 1 pause
endlocal
