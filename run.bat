@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="
if exist ".venv-run\Scripts\python.exe" (
    set "PYTHON_EXE=.venv-run\Scripts\python.exe"
) else if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PYTHON_EXE set "PYTHON_EXE=%%P"
    )
)

if not defined PYTHON_EXE (
    echo [ERROR] Python executable not found. Create a virtual environment or add Python to PATH.
    pause
    exit /b 1
)

if not exist "instance\academic_analytics.db" (
    echo Initializing database for first run...
    "%PYTHON_EXE%" -m flask --app app init-db
    if errorlevel 1 (
        echo [ERROR] Database initialization failed.
        pause
        exit /b 1
    )
)

set "HOST=127.0.0.1"
if "%PORT%"=="" set "PORT=5050"

echo Starting AI-Based Student Performance Prediction System...
echo Using Python: %PYTHON_EXE%
echo Open http://%HOST%:%PORT% in your browser.
echo Press Ctrl+C to stop the server.
echo.

"%PYTHON_EXE%" -m flask --app app run --host %HOST% --port %PORT%
if errorlevel 1 (
    echo.
    echo [ERROR] Server exited with an error.
    pause
    exit /b 1
)
