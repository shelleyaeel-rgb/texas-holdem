@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if exist "%~dp0runtime\python.exe" goto bundled
where py.exe >nul 2>nul
if not errorlevel 1 goto launcher
where python.exe >nul 2>nul
if not errorlevel 1 goto system
echo Please extract the complete Windows ZIP before starting the game.
pause
exit /b 1

:bundled
"%~dp0runtime\python.exe" -B -X utf8 "%~dp0holdem.py"
goto finish

:launcher
py -3 -B -X utf8 "%~dp0holdem.py"
goto finish

:system
python -B -X utf8 "%~dp0holdem.py"

:finish
set "game_status=%errorlevel%"
pause
exit /b %game_status%
