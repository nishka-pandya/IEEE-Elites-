@echo off
REM ============================================================
REM  Agentic Squid Game - one-time environment setup (Windows)
REM  Creates .venv with Python 3.13 and installs requirements.
REM  Double-click this file, or run it from a terminal in this folder.
REM ============================================================
setlocal
cd /d "%~dp0"
set PYVER=3.13

echo.
echo [1/4] Looking for Python %PYVER% ...
py -%PYVER% --version >nul 2>&1
if errorlevel 1 (
    echo     Python %PYVER% not found. Installing it with the Python install manager...
    py install %PYVER%
    py -%PYVER% --version >nul 2>&1
    if errorlevel 1 (
        echo.
        echo     Could not install Python %PYVER% automatically.
        echo     Install it from https://www.python.org/downloads/ ^(or run: py install %PYVER%^)
        echo     then run this script again.
        pause
        exit /b 1
    )
)
py -%PYVER% --version

echo.
echo [2/4] Creating virtual environment in .venv ...
if exist ".venv\Scripts\python.exe" (
    echo     .venv already exists - reusing it. Delete the .venv folder to start over.
) else (
    py -%PYVER% -m venv .venv
    if errorlevel 1 (
        echo     Failed to create .venv
        pause
        exit /b 1
    )
)

echo.
echo [3/4] Upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet

echo.
echo [4/4] Installing requirements (anthropic, fastapi, uvicorn, websockets) ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo     Package install failed - see the error above.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  Done! Environment ready in .venv  (Python %PYVER%)
echo.
echo  Every time you open a new terminal in this folder:
echo      .venv\Scripts\activate
echo      set ANTHROPIC_API_KEY=sk-ant-...
echo      python launch.py --roster agents.json --tournament spartan
echo.
echo  Or skip activation and use run.bat:
echo      run.bat launch.py --roster agents.json --tournament spartan
echo  Free test without the API:
echo      run.bat launch.py --tournament test --mock
echo ============================================================
pause
