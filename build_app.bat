@echo off
setlocal enabledelayedexpansion

set TARGET=N:\RoyalRips

:: 1. Kill the app if running
echo Closing RoyalRips if running...
taskkill /f /im RoyalRips.exe >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo App closed.
) else (
    echo App was not running.
)
timeout /t 1 /nobreak >nul

:: 2. Check for required assets
echo.
echo Checking assets...
if not exist "icon.ico" echo Warning: icon.ico not found. Using default icon.
if not exist "Image_Complete.png" echo Warning: Image_Complete.png not found.
if not exist "Image_Active.png" echo Warning: Image_Active.png not found.
if not exist "Image_Inactive.png" echo Warning: Image_Inactive.png not found.
if not exist "Image_Incomplete.png" echo Warning: Image_Incomplete.png not found.
if not exist "Image_Fetched.png" echo Warning: Image_Fetched.png not found.
if not exist "Image_Hidden.png" echo Warning: Image_Hidden.png not found.
if not exist "success_longer.wav" echo Warning: success_longer.wav not found.

:: 3. Build the executable
echo.
echo Building RoyalRips...

:: Clean up old build folders
if exist build rd /s /q build
if exist dist rd /s /q dist

:: Create and use an isolated build environment
echo Setting up isolated build environment...
if exist build_venv rd /s /q build_venv
python -m venv build_venv
call build_venv\Scripts\activate.bat

echo Installing ONLY required dependencies...
python -m pip install --upgrade pip >nul
python -m pip install Pillow ebooklib PyQt6 PyQt6-WebEngine PyInstaller >nul

echo Packaging RoyalRips...

set HIDDEN_IMPORTS=--hidden-import=PIL.Image --hidden-import=ebooklib --hidden-import=PyQt6.QtWebEngineWidgets

set DATA_FILES=--add-data "Editor.py;." --add-data "Image_Complete.png;." --add-data "Image_Active.png;." --add-data "Image_Inactive.png;." --add-data "Image_Incomplete.png;." --add-data "Image_Fetched.png;." --add-data "Image_Hidden.png;." --add-data "icon.ico;." --add-data "success_longer.wav;."

set EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtPositioning --exclude-module PyQt6.QtPrintSupport --exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQuickWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns

python -m PyInstaller --noconsole --onefile --icon="icon.ico" %DATA_FILES% %HIDDEN_IMPORTS% %EXCLUDES% --clean --name "RoyalRips" "RoyalRips.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo Build FAILED! Check the output above for errors.
    call deactivate
    if exist build_venv rd /s /q build_venv
    pause
    exit /b 1
) else (
    echo Build Complete!
)

:: Build Editor.exe
echo.
echo Building Editor...
set EDITOR_EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtPositioning --exclude-module PyQt6.QtPrintSupport --exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQuickWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns --exclude-module tkinter --exclude-module PIL --exclude-module ebooklib

python -m PyInstaller --noconsole --onefile --icon="icon.ico" --hidden-import=PyQt6.QtWebEngineWidgets %EDITOR_EXCLUDES% --clean --name "Editor" "Editor.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo Editor build FAILED!
    call deactivate
    if exist build_venv rd /s /q build_venv
    pause
    exit /b 1
) else (
    echo Editor build Complete!
)

:: Deactivate and clean up the environment
call deactivate
if exist build_venv rd /s /q build_venv

:: 4. Deploy to target directory
echo.
echo Deploying to %TARGET%...

:: Create target if missing
if not exist "%TARGET%" mkdir "%TARGET%"

:: Delete old files, preserving Settings.ini, Editor.ini and Books/
echo Cleaning old files (preserving Settings.ini and Editor.ini)...
for /f "delims=" %%f in ('dir "%TARGET%" /b /a-d 2^>nul ^| find /v "Settings.ini" ^| find /v "Editor.ini"') do (
    del "%TARGET%\%%f" >nul 2>&1
)

:: Copy built executables
echo Copying RoyalRips.exe...
copy /y "dist\RoyalRips.exe" "%TARGET%\RoyalRips.exe" >nul
echo Copying Editor.exe...
copy /y "dist\Editor.exe" "%TARGET%\Editor.exe" >nul

:: Copy asset files for unfrozen / portable use
echo Copying asset files...
copy /y "Image_Complete.png" "%TARGET%\" >nul 2>&1
copy /y "Image_Active.png" "%TARGET%\" >nul 2>&1
copy /y "Image_Inactive.png" "%TARGET%\" >nul 2>&1
copy /y "Image_Incomplete.png" "%TARGET%\" >nul 2>&1
copy /y "Image_Fetched.png" "%TARGET%\" >nul 2>&1
copy /y "Image_Hidden.png" "%TARGET%\" >nul 2>&1
copy /y "icon.ico" "%TARGET%\" >nul 2>&1
copy /y "success_longer.wav" "%TARGET%\" >nul 2>&1

echo.
echo Deployment complete!
echo %TARGET%\RoyalRips.exe

:: Beep to indicate completion
powershell -c [console]::beep(1000,500)
pause
