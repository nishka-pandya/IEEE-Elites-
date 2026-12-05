@echo off
REM Runs a game with the project's .venv Python, no activation needed.
REM   run.bat red_light_green_light.py --agents agents.json --players 8
REM   run.bat tug_of_war.py --mock
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo No .venv found. Run setup_env.bat first.
    exit /b 1
)
if "%~1"=="" (
    echo Usage: run.bat ^<game.py^> [options]
    echo   e.g. run.bat red_light_green_light.py --agents agents.json --players 8
    exit /b 1
)
".venv\Scripts\python.exe" %*
