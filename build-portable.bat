@echo off
setlocal

rem Builds dist\MTPDFLogo-portable.zip: unzip anywhere and run MTPDFLogo.exe, no Python needed.
set "PROJECT_DIR=%~dp0"
set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\python.exe"
set "STAGE_DIR=%PROJECT_DIR%build\portable"
set "APP_DIR=%STAGE_DIR%\MTPDFLogo"
set "DIST_DIR=%PROJECT_DIR%dist"
set "ZIP_PATH=%DIST_DIR%\MTPDFLogo-portable.zip"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] .venv was not found. Run install.bat first.
    if not "%MTPDFLOGO_NO_PAUSE%"=="1" pause
    exit /b 1
)

echo [1/3] Ensuring build tools...
"%PYTHON_EXE%" -m PyInstaller --version >nul 2>nul
if errorlevel 1 "%PYTHON_EXE%" -m pip install "pyinstaller>=6,<7"
if errorlevel 1 goto build_failed

echo [2/3] Building MTPDFLogo.exe...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --log-level WARN --distpath "%STAGE_DIR%" --workpath "%PROJECT_DIR%build\pyinstaller" "%PROJECT_DIR%scripts\mtpdflogo.spec"
if errorlevel 1 goto build_failed
copy "%PROJECT_DIR%README_DISTRIBUTION_TH.md" "%APP_DIR%\README_DISTRIBUTION_TH.md" >nul
if errorlevel 1 goto build_failed
robocopy "%PROJECT_DIR%docs" "%APP_DIR%\docs" USER_MANUAL_TH.md >nul
if errorlevel 8 goto build_failed
robocopy "%PROJECT_DIR%docs\images" "%APP_DIR%\docs\images" >nul
if errorlevel 8 goto build_failed

echo [3/3] Creating zip...
if not exist "%DIST_DIR%" mkdir "%DIST_DIR%"
if exist "%ZIP_PATH%" del "%ZIP_PATH%"
rem Compress-Archive writes backslashes in entry names, which other systems cannot unzip.
"%PYTHON_EXE%" -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2], 'MTPDFLogo')" "%DIST_DIR%\MTPDFLogo-portable" "%STAGE_DIR%"
if errorlevel 1 goto build_failed

echo.
echo Portable package finished:
echo %ZIP_PATH%
if not "%MTPDFLOGO_NO_PAUSE%"=="1" pause
exit /b 0

:build_failed
echo.
echo [ERROR] Portable build failed. Check the output above.
if not "%MTPDFLOGO_NO_PAUSE%"=="1" pause
exit /b 1
