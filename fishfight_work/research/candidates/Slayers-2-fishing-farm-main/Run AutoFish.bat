@echo off
title AutoFish
cd /d "%~dp0"
setlocal EnableDelayedExpansion

rem numpy installs into Python's per-user site-packages. If this variable is set
rem in the environment, that folder is ignored and numpy looks "missing".
rem Clearing it affects only this window, not the rest of the system.
set "PYTHONNOUSERSITE="

rem ---------------------------------------------------------------- find Python
set "PY="
for %%C in (py python python3) do (
    if not defined PY (
        %%C -c "import sys" >nul 2>&1
        if !errorlevel! equ 0 set "PY=%%C"
    )
)
if not defined PY call :trypath "C:\Python314\python.exe"
if not defined PY call :trypath "C:\Python313\python.exe"
if not defined PY call :trypath "C:\Python312\python.exe"
if not defined PY call :trypath "%LocalAppData%\Programs\Python\Python314\python.exe"
if not defined PY call :trypath "%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY call :trypath "%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY goto nopython

rem ---------------------------------------------------------------- dependencies
"%PY%" -c "import numpy" >nul 2>&1
if not errorlevel 1 goto run

echo.
echo   First run: installing what AutoFish needs (numpy)...
echo.
"%PY%" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo   pip is missing - setting it up first...
    "%PY%" -m ensurepip --upgrade
)
"%PY%" -m pip install --user -r requirements.txt
"%PY%" -c "import numpy" >nul 2>&1
if not errorlevel 1 goto installed

rem "--user" is rejected inside a virtualenv, and on some system installs.
echo.
echo   Retrying without --user...
"%PY%" -m pip install -r requirements.txt
"%PY%" -c "import numpy" >nul 2>&1
if errorlevel 1 goto pipfail

:installed
echo.
echo   Done.
echo.

rem ---------------------------------------------------------------- go
:run
"%PY%" autofish_gui.py
if errorlevel 1 (
    echo.
    echo   ---------------------------------------------
    echo   AutoFish exited with an error ^(shown above^).
    echo   ---------------------------------------------
    pause
)
exit /b 0

:nopython
echo.
echo   ============================================================
echo    Python is not installed ^(or is not on your PATH^).
echo.
echo    1. Get it from:  https://www.python.org/downloads/
echo    2. In the installer, TICK "Add python.exe to PATH"
echo       - it is at the bottom of the first screen and easy to miss.
echo    3. Reboot or just re-run this file afterwards.
echo.
echo    AutoFish needs Python 3.9 or newer.
echo   ============================================================
echo.
pause
exit /b 1

:pipfail
echo.
echo   ============================================================
echo    Could not install numpy automatically.
echo.
echo    Try running this yourself in a terminal:
echo        "%PY%" -m pip install --user numpy
echo.
echo    If that fails, copy this whole window and send it over.
echo   ============================================================
echo.
pause
exit /b 1

:trypath
if exist "%~1" (
    "%~1" -c "import sys" >nul 2>&1
    if !errorlevel! equ 0 set "PY=%~1"
)
goto :eof
