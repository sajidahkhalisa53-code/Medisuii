@echo off
chcp 65001 >nul
title MediSuii - Bagikan lewat Wi-Fi
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo.
    echo  [!] Python belum terinstal di komputer ini.
    echo      Unduh Python 3.9 atau lebih baru di https://www.python.org/downloads/
    echo      Saat instalasi, centang "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

findstr /r /c:"^jenis *= *mysql" config.ini >nul 2>nul && (
    echo.
    echo  Basis data: MySQL di XAMPP. Pastikan MySQL sudah di-START di XAMPP Control Panel.
    echo.
)

%PY% bagikan.py wifi
if errorlevel 1 (
    echo.
    echo  [!] Aplikasi berhenti karena ada masalah. Lihat pesan di atas.
)
pause
