@echo off
setlocal enabledelayedexpansion

set TARGET=N:\RoyalRips
set SHARED=dist\RoyalRips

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
if not exist "resources\icon.ico" echo Warning: resources\icon.ico not found.
if not exist "resources\Image_Complete.png" echo Warning: resources\Image_Complete.png not found.
if not exist "resources\Image_Active.png" echo Warning: resources\Image_Active.png not found.
if not exist "resources\Image_Inactive.png" echo Warning: resources\Image_Inactive.png not found.
if not exist "resources\Image_Incomplete.png" echo Warning: resources\Image_Incomplete.png not found.
if not exist "resources\Image_Fetched.png" echo Warning: resources\Image_Fetched.png not found.
if not exist "resources\Image_Hidden.png" echo Warning: resources\Image_Hidden.png not found.
if not exist "resources\success_longer.wav" echo Warning: resources\success_longer.wav not found.

:: 3. Build executables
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

set DATA_FILES=--add-data "resources;resources" --add-data "scripts;scripts"

set EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns

python -m PyInstaller --noconsole --onedir --distpath "dist" --icon="resources\icon.ico" %DATA_FILES% %HIDDEN_IMPORTS% %EXCLUDES% --clean --name "RoyalRips" "RoyalRips.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo RoyalRips build FAILED!
    call deactivate
    if exist build_venv rd /s /q build_venv
    pause
    exit /b 1
) else (
    echo RoyalRips build Complete!
)

:: Build Editor.exe to a temp dir, then merge into shared dir
echo.
echo Building Editor...
set EDITOR_EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns --exclude-module tkinter --exclude-module PIL --exclude-module ebooklib

if exist dist\tmp_editor rd /s /q dist\tmp_editor
python -m PyInstaller --noconsole --onedir --distpath "dist\tmp_editor" --icon="resources\icon.ico" --hidden-import=PyQt6.QtWebEngineWidgets %EDITOR_EXCLUDES% --clean --name "Editor" "Editor.py"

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

:: Merge Editor.exe into the shared RoyalRips directory
echo Merging Editor.exe into shared directory...
copy /y "dist\tmp_editor\Editor\Editor.exe" "%SHARED%\Editor.exe" >nul
rd /s /q dist\tmp_editor

:: Build RoyalRipsHeadless.exe — imports RoyalRips with --checkfetch --showoutput baked in
echo.
echo Building RoyalRipsHeadless...
set HEADLESS_EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns

if exist dist\tmp_headless rd /s /q dist\tmp_headless
python -m PyInstaller --console --onedir --distpath "dist\tmp_headless" --icon="resources\icon.ico" %DATA_FILES% %HIDDEN_IMPORTS% %HEADLESS_EXCLUDES% --clean --name "RoyalRipsHeadless" "RoyalRipsHeadless.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo RoyalRipsHeadless build FAILED!
    call deactivate
    if exist build_venv rd /s /q build_venv
    pause
    exit /b 1
) else (
    echo RoyalRipsHeadless build Complete!
)

copy /y "dist\tmp_headless\RoyalRipsHeadless\RoyalRipsHeadless.exe" "%SHARED%\RoyalRipsHeadless.exe" >nul
rd /s /q dist\tmp_headless

:: Deactivate and clean up the environment
call deactivate
if exist build_venv rd /s /q build_venv

:: 4. Deploy to target directory
echo.
echo Deploying to %TARGET%...

:: Create target if missing
if not exist "%TARGET%" mkdir "%TARGET%"

:: Delete everything except Settings.ini, Editor.ini, Books/, Backups/, and logs/
echo Cleaning old files (preserving Settings.ini, Editor.ini, Books/, Backups/, logs/)...
for /d %%d in ("%TARGET%\*") do (
    if /i not "%%~nxd"=="Books" if /i not "%%~nxd"=="Backups" if /i not "%%~nxd"=="logs" rd /s /q "%%d" >nul 2>&1
)
for /f "delims=" %%f in ('dir "%TARGET%" /b /a-d 2^>nul ^| find /v "Settings.ini" ^| find /v "Editor.ini"') do (
    del "%TARGET%\%%f" >nul 2>&1
)

:: Copy everything from the shared onedir folder
echo Copying build output...
xcopy "%SHARED%\*" "%TARGET%\" /E /Y /Q >nul

echo.
echo Deployment complete!
echo %TARGET%\RoyalRips.exe

:: Beep to indicate completion
powershell -c [console]::beep(1000,500)
pause
