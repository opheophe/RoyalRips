@echo off
echo Building RoyalRips...

:: 1. Check for required assets
if not exist "icon.ico" (
    echo Warning: icon.ico not found. Using default icon.
)

if not exist "Image_Complete.png" (
    echo Warning: Image_Complete.png not found.
)
if not exist "Image_Active.png" (
    echo Warning: Image_Active.png not found.
)
if not exist "Image_Incomplete.png" (
    echo Warning: Image_Incomplete.png not found.
)
if not exist "Image_Fetched.png" (
    echo Warning: Image_Fetched.png not found.
)
if not exist "Image_Hidden.png" (
    echo Warning: Image_Hidden.png not found.
)
if not exist "success_longer.wav" (
    echo Warning: success_longer.wav not found. Sound may fail.
)

:: 2. Clean up old build folders
if exist build rd /s /q build
if exist dist rd /s /q dist

:: 3. Check for dependencies
echo Checking dependencies...
set MISSING=0

python -c "import PIL" >nul 2>&1 || (echo Missing: Pillow && set MISSING=1)
python -c "import ebooklib" >nul 2>&1 || (echo Missing: EbookLib && set MISSING=1)
python -c "import PyQt6" >nul 2>&1 || (echo Missing: PyQt6 && set MISSING=1)
python -c "import PyQt6.QtWebEngineWidgets" >nul 2>&1 || (echo Missing: PyQt6-WebEngine && set MISSING=1)
python -c "import PyInstaller" >nul 2>&1 || (echo Missing: PyInstaller && set MISSING=1)

if %MISSING%==1 (
    echo.
    echo ERROR: Missing critical dependencies!
    echo Please run: python -m pip install -r requirements.txt
    pause
    exit /b
)

:: 4. Run PyInstaller
echo Packaging RoyalRips with dependencies...

:: Define Hidden Imports
set HIDDEN_IMPORTS=--hidden-import=PIL.Image --hidden-import=ebooklib --hidden-import=PyQt6.QtWebEngineWidgets

:: Define Data Files
set DATA_FILES=--add-data "Editor.py;." --add-data "Image_Complete.png;." --add-data "Image_Active.png;." --add-data "Image_Incomplete.png;." --add-data "Image_Fetched.png;." --add-data "Image_Hidden.png;." --add-data "success_longer.wav;."

python -m PyInstaller --noconsole --onefile --icon="icon.ico" %DATA_FILES% %HIDDEN_IMPORTS% --clean --name "RoyalRips" "RoyalRips.py"

echo.
if %ERRORLEVEL% NEQ 0 (
    echo Build FAILED! Check the output above for errors.
) else (
    echo.
    echo Build Complete! Check the 'dist' folder.
    echo dist\RoyalRips.exe
)

:: Beep to indicate completion
powershell -c [console]::beep(1000,500)
