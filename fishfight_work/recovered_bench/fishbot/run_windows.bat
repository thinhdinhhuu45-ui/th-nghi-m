@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  fishbot - cai dat va kiem tra nhanh (Windows)
echo ============================================================
where python >nul 2>nul
if errorlevel 1 (
  echo [LOI] Chua co Python. Tai tai https://www.python.org/downloads/
  echo       Khi cai NHO TICK "Add Python to PATH", xong chay lai file nay.
  pause
  exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo [LOI] Can Python 3.10 tro len. Ban dang co:
  python --version
  pause
  exit /b 1
)
echo [1/3] Cai thu vien can thiet: numpy, opencv-python, mss ...
python -m pip install --quiet numpy opencv-python mss
if errorlevel 1 (
  echo [LOI] Cai thu vien that bai - kiem tra mang roi chay lai.
  pause
  exit /b 1
)
echo [2/3] Kiem tra bo kiem (hash) ...
python bench\hash_lock.py
echo [3/3] Smoke test (~20 giay) ...
python tools\smoke_test.py
echo.
echo ------------------------------------------------------------
echo  Neu thay "SMOKE TEST: ALL PASS" la may ban chay duoc.
echo  Buoc tiep theo (khi thanh do dang hien tren man hinh):
echo     python tools\find_bar.py
echo ------------------------------------------------------------
pause
