@echo off
setlocal

rem moum player on the verification sandbox (_dev\sandbox) - never on your real library or settings.
rem   run_sandbox.bat          start (builds the sandbox the first time)
rem   run_sandbox.bat reset    build the sandbox again from scratch, then start

cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo [sandbox] Run run_moum_player.bat once first, so the virtual environment exists.
    goto :end
)

if /i "%~1"=="reset" (
    venv\Scripts\python.exe _dev\make_sandbox.py --reset
) else (
    venv\Scripts\python.exe _dev\make_sandbox.py
)
if errorlevel 1 goto :end

set "MOUM_PLAYER_APP_DATA_DIR=%~dp0_dev\sandbox\player_data"
set "MOUM_DECK_APP_DATA_DIR=%~dp0_dev\sandbox\deck_data"
set "MOUM_PLAYER_MUSIC_DIR=%~dp0_dev\sandbox\library\Music"
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
echo [sandbox] Starting moum player on _dev\sandbox ...
venv\Scripts\python.exe -m moum_player.main

:end
endlocal
