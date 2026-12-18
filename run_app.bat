@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE="
if exist ".venv-run\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv-run\Scripts\python.exe"
) else if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if not errorlevel 1 set "PYTHON_EXE=python"
)

if "%PYTHON_EXE%"=="" (
    echo [ERROR] Python executable not found. Please create a virtual environment or install Python.
    pause
    exit /b 1
)

if not exist "instance\academic_analytics.db" (
    echo Initializing database...
    "%PYTHON_EXE%" -m flask --app app init-db
    if errorlevel 1 (
        echo [ERROR] Database initialization failed.
        pause
        exit /b 1
    )
)

echo Starting AI-Based Student Performance Prediction System...
echo Open http://127.0.0.1:5050 in your browser. Press Ctrl+C to stop.
"%PYTHON_EXE%" -m flask --app app run --host 127.0.0.1 --port 5050
if errorlevel 1 (
    echo.
    echo [ERROR] Application exited with an error.
    pause
    exit /b 1
)

endlocal
