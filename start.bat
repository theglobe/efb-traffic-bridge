@echo off
rem Starts RTL1090 (if not already running) and the ADS-B -> GDL90 bridge.
rem Extra arguments are passed on, e.g.:  start.bat --lat -23.43 --lon -46.47 --target 192.168.1.50
cd /d "%~dp0"
tasklist /FI "IMAGENAME eq rtl1090.exe" | find /I "rtl1090.exe" >nul
if errorlevel 1 (
    echo Starting RTL1090 - press START in its window if it is not running.
    start "" /D "C:\Radio\RTL1090" "C:\Radio\RTL1090\rtl1090.exe"
    timeout /t 4 >nul
)
python -I adsb2gdl90.py %*
pause
