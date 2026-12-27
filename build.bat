@echo off
setlocal

set "PROJECT_DIR=%~dp0"
set "PYTHON_EXE=%PROJECT_DIR%.venv\Scripts\python.exe"
set "DIST_DIR=%PROJECT_DIR%dist"
set "STAGE_DIR=%PROJECT_DIR%build\installer\MTPDFLogo"
set "ZIP_PATH=%DIST_DIR%\MTPDFLogo-installer.zip"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Python environment was not found:
    echo         %PYTHON_EXE%
    echo.
    echo Run install.bat first.
    pause
    exit /b 1
)

echo [1/4] Ensuring build/test dependencies...
"%PYTHON_EXE%" -m pip install -c "%PROJECT_DIR%constraints.txt" -e "%PROJECT_DIR%.[dev]"
if errorlevel 1 goto build_failed

echo [2/4] Running tests and lint...
"%PYTHON_EXE%" -m ruff check app tests
if errorlevel 1 goto build_failed
"%PYTHON_EXE%" -m pytest -q
if errorlevel 1 goto build_failed

echo [3/4] Preparing installer files...
if exist "%STAGE_DIR%" rmdir /s /q "%STAGE_DIR%"
mkdir "%STAGE_DIR%"
if errorlevel 1 goto build_failed

robocopy "%PROJECT_DIR%app" "%STAGE_DIR%\app" /E /XD __pycache__ mtpdflogo.egg-info .pytest_cache .ruff_cache /XF *.pyc *.pyo >nul
if errorlevel 8 goto build_failed
robocopy "%PROJECT_DIR%config" "%STAGE_DIR%\config" /E >nul
if errorlevel 8 goto build_failed
robocopy "%PROJECT_DIR%docs" "%STAGE_DIR%\docs" /E >nul
if errorlevel 8 goto build_failed
robocopy "%PROJECT_DIR%tests" "%STAGE_DIR%\tests" /E /XD __pycache__ .pytest_cache .ruff_cache /XF *.pyc *.pyo >nul
if errorlevel 8 goto build_failed

copy "%PROJECT_DIR%constraints.txt" "%STAGE_DIR%\constraints.txt" >nul
copy "%PROJECT_DIR%pyproject.toml" "%STAGE_DIR%\pyproject.toml" >nul
copy "%PROJECT_DIR%install.bat" "%STAGE_DIR%\install.bat" >nul
copy "%PROJECT_DIR%install.ps1" "%STAGE_DIR%\install.ps1" >nul
copy "%PROJECT_DIR%start.bat" "%STAGE_DIR%\start.bat" >nul
copy "%PROJECT_DIR%start-debug.bat" "%STAGE_DIR%\start-debug.bat" >nul
copy "%PROJECT_DIR%install.sh" "%STAGE_DIR%\install.sh" >nul
copy "%PROJECT_DIR%start.sh" "%STAGE_DIR%\start.sh" >nul
copy "%PROJECT_DIR%run_mtpdflogo.bat" "%STAGE_DIR%\run_mtpdflogo.bat" >nul
copy "%PROJECT_DIR%README_DISTRIBUTION_TH.md" "%STAGE_DIR%\README_DISTRIBUTION_TH.md" >nul

echo [4/4] Creating installer zip...
if not exist "%DIST_DIR%" mkdir "%DIST_DIR%"
if exist "%ZIP_PATH%" del "%ZIP_PATH%"
rem Compress-Archive writes backslashes in entry names, which other systems cannot unzip.
"%PYTHON_EXE%" -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2], 'MTPDFLogo')" "%DIST_DIR%\MTPDFLogo-installer" "%PROJECT_DIR%build\installer"
if errorlevel 1 goto build_failed

echo.
echo Installer package finished:
echo %ZIP_PATH%
echo.
exit /b 0

:build_failed
echo.
echo [ERROR] Build failed.
echo.
if "%MTPDFLOGO_NO_PAUSE%"=="1" exit /b 1
pause
exit /b 1
