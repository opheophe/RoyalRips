@echo off
setlocal
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto run

echo.
echo  Creating virtual environment .venv ...
py -3.13 -m venv .venv
if errorlevel 1 python -m venv .venv
if errorlevel 1 goto error

echo  Installing dependencies ...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto error

:run
echo.
echo  Starting RoyalRips at  http://localhost:8098
echo  Press Ctrl+C to stop.
echo.
"%PY%" RoyalRips.py %*
if errorlevel 1 goto error
goto :eof

:error
echo.
echo Something went wrong. Check the messages above.
echo Make sure Python 3.13 is installed and on your PATH.
pause
exit /b 1
