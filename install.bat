@echo off
setlocal

rem Downloads and installs everything the program needs; the steps are in install.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%MTPDFLOGO_NO_PAUSE%"=="1" pause
exit /b %EXIT_CODE%
