@echo off
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
    echo Python 3.11 or newer is required. Install Python from python.org and try again.
    pause
    exit /b 1
)

py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo Python 3.11 or newer is required. Install Python from python.org and try again.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 goto failed
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    if errorlevel 1 goto failed
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 goto failed
)

".venv\Scripts\python.exe" -c "import dotenv" >nul 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 goto failed
)

if not exist ".env" (
    copy ".env.example" ".env" >nul
    start "" notepad.exe "%~dp0.env"
    echo Add your Gemini API key and local PostgreSQL connection to .env, save it, then run this file again.
    pause
    exit /b 0
)

".venv\Scripts\python.exe" -m candordb.launcher
goto done

:failed
echo CandorDB setup failed. Check your internet connection and Python installation.
pause

:done
