@echo off
chcp 65001 >nul
title MediSuii - Pasang alamat localhost/medisuii
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo.
    echo  [!] Python belum terinstal di komputer ini.
    echo.
    pause
    exit /b 1
)

echo.
echo  Memasang alamat http://localhost/medisuii di Apache XAMPP (cukup sekali) ...
%PY% pasang_localhost.py %*
echo.
pause
