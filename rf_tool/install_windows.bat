@echo off
setlocal
cd /d "%~dp0"

echo === RF Tool v1.0 Windows Kurulumu ===
where python >nul 2>nul
if errorlevel 1 (
    echo [HATA] Python bulunamadi. Lutfen Python 3.10+ kurun ve PATH'e ekleyin.
    pause
    exit /b 1
)

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [HATA] Bagimliliklar kurulamadi.
    pause
    exit /b 1
)

echo.
echo [OK] Python paketleri kuruldu!
echo      HackRF kontrolu: run_windows.bat --check
echo      GUI baslatma:    run_windows.bat
echo      Canli sweep:     run_windows.bat --mode sweep --start 87.5 --stop 108 --autostart
pause
