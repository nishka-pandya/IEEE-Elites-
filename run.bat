@echo off
REM Runs a game with the project's .venv Python, no activation needed.
REM   run.bat launch.py --roster agents.json --tournament spartan
REM   run.bat launch.py --tournament test --mock
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo No .venv found. Run setup_env.bat first.
    exit /b 1
)
if "%~1"=="" (
    echo Usage: run.bat ^<game.py^> [options]
    echo   e.g. run.bat launch.py --roster agents.json --tournament spartan
    exit /b 1
)
".venv\Scripts\python.exe" %*
