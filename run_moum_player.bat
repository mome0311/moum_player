@echo off
setlocal

cd /d "%~dp0"

echo ============================================
echo  moum player - launcher
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [moum player] ERROR: "python" was not found on PATH.
    echo Install Python 3.11 or newer from https://www.python.org/downloads/
    echo and make sure "Add python.exe to PATH" is checked during setup.
    goto :end
)

if not exist "venv\Scripts\python.exe" (
    echo [moum player] Creating a virtual environment in "venv"...
    python -m venv venv
    if not exist "venv\Scripts\python.exe" (
        echo [moum player] ERROR: Failed to create the virtual environment.
        goto :end
    )
)

call venv\Scripts\activate.bat
if errorlevel 1 (
    echo [moum player] ERROR: Failed to activate the virtual environment.
    goto :end
)

python -c "import PySide6, sounddevice, soundfile, numpy, mutagen, truststore" >nul 2>nul
if errorlevel 1 (
    echo [moum player] Installing dependencies from requirements.txt...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [moum player] ERROR: Dependency install failed. See the messages above.
        goto :end
    )
)

set PYTHONPATH=%~dp0src;%PYTHONPATH%
echo [moum player] Starting moum player...
echo.
python -m moum_player.main
if errorlevel 1 (
    echo.
    echo [moum player] moum player exited with an error. See the messages above.
)

:end
echo.
pause
endlocal
