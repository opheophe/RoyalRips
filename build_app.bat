@echo off
echo Building RoyalRips...

:: 1. Check for required assets
if not exist "icon.ico" echo Warning: icon.ico not found. Using default icon.
if not exist "Image_Complete.png" echo Warning: Image_Complete.png not found.
if not exist "Image_Active.png" echo Warning: Image_Active.png not found.
if not exist "Image_Inactive.png" echo Warning: Image_Inactive.png not found.
if not exist "Image_Incomplete.png" echo Warning: Image_Incomplete.png not found.
if not exist "Image_Fetched.png" echo Warning: Image_Fetched.png not found.
if not exist "Image_Hidden.png" echo Warning: Image_Hidden.png not found.
if not exist "success_longer.wav" echo Warning: success_longer.wav not found.

:: 2. Clean up old build folders
if exist build rd /s /q build
if exist dist rd /s /q dist

:: 3. Create and use an isolated, clean environment (The Diet Plan)
echo Setting up isolated build environment...
if exist build_venv rd /s /q build_venv
python -m venv build_venv
call build_venv\Scripts\activate.bat

echo Installing ONLY required dependencies...
python -m pip install --upgrade pip >nul
python -m pip install Pillow ebooklib PyQt6 PyQt6-WebEngine PyInstaller >nul

:: 4. Define PyInstaller Configurations
echo Packaging RoyalRips...

:: Define Hidden Imports
set HIDDEN_IMPORTS=--hidden-import=PIL.Image --hidden-import=ebooklib --hidden-import=PyQt6.QtWebEngineWidgets

:: Define Data Files
set DATA_FILES=--add-data "Editor.py;." --add-data "Image_Complete.png;." --add-data "Image_Active.png;." --add-data "Image_Inactive.png;." --add-data "Image_Incomplete.png;." --add-data "Image_Fetched.png;." --add-data "Image_Hidden.png;." --add-data "icon.ico;." --add-data "success_longer.wav;."

:: Aggressively exclude unused, heavy PyQt6 modules
set EXCLUDES=--exclude-module PyQt6.Qt3DAnimation --exclude-module PyQt6.Qt3DCore --exclude-module PyQt6.Qt3DExtras --exclude-module PyQt6.Qt3DInput --exclude-module PyQt6.Qt3DLogic --exclude-module PyQt6.Qt3DRender --exclude-module PyQt6.QtBluetooth --exclude-module PyQt6.QtCharts --exclude-module PyQt6.QtDataVisualization --exclude-module PyQt6.QtDBus --exclude-module PyQt6.QtDesigner --exclude-module PyQt6.QtHelp --exclude-module PyQt6.QtHttpServer --exclude-module PyQt6.QtMultimedia --exclude-module PyQt6.QtMultimediaWidgets --exclude-module PyQt6.QtNfc --exclude-module PyQt6.QtOpenGL --exclude-module PyQt6.QtOpenGLWidgets --exclude-module PyQt6.QtPdf --exclude-module PyQt6.QtPdfWidgets --exclude-module PyQt6.QtPositioning --exclude-module PyQt6.QtPrintSupport --exclude-module PyQt6.QtQuick --exclude-module PyQt6.QtQuickWidgets --exclude-module PyQt6.QtRemoteObjects --exclude-module PyQt6.QtSensors --exclude-module PyQt6.QtSerialPort --exclude-module PyQt6.QtSpatialAudio --exclude-module PyQt6.QtSql --exclude-module PyQt6.QtStateMachine --exclude-module PyQt6.QtSvg --exclude-module PyQt6.QtSvgWidgets --exclude-module PyQt6.QtTest --exclude-module PyQt6.QtTextToSpeech --exclude-module PyQt6.QtWebSockets --exclude-module PyQt6.QtXml --exclude-module PyQt6.QtXmlPatterns

:: Run PyInstaller
:: NOTE: PyInstaller auto-detects UPX if it's in PATH. Install UPX from https://upx.github.io
:: for additional ~50-70% compression of the final executable.
python -m PyInstaller --noconsole --onefile --icon="icon.ico" %DATA_FILES% %HIDDEN_IMPORTS% %EXCLUDES% --clean --name "RoyalRips" "RoyalRips.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo Build FAILED! Check the output above for errors.
) else (
    echo Build Complete! Check the 'dist' folder.
    echo dist\RoyalRips.exe
)

:: Deactivate and clean up the environment
call deactivate
rd /s /q build_venv

:: Beep to indicate completion
powershell -c [console]::beep(1000,500)