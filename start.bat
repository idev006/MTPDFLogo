@echo off
setlocal
chcp 65001 >nul

set "PROJECT_DIR=%~dp0"
set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\pythonw.exe"
set "PYTHONPATH=%PROJECT_DIR%app"

rem A folder copied from another computer has a .venv that does not start here.
"%PROJECT_DIR%.venv\Scripts\python.exe" -c "" >nul 2>nul
if errorlevel 1 (
    echo ยังไม่ได้ติดตั้งโปรแกรมในเครื่องนี้
    echo กรุณากด install.bat ก่อน
    echo.
    pause
    exit /b 1
)

start "MTPDFLogo" "%PYTHON_EXE%" -m mtpdflogo
exit /b 0
