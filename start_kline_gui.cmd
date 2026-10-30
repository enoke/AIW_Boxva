@echo off
setlocal
cd /d "%~dp0"

py -3.12 "%~dp0kline_gui.py"
set "KLINE_GUI_EXIT_CODE=%ERRORLEVEL%"

if "%KLINE_GUI_EXIT_CODE%"=="0" exit /b 0

echo.
echo K Line Viewer failed to start with Python 3.12.
echo Review the error above and confirm Python 3.12 dependencies are installed.
pause
exit /b %KLINE_GUI_EXIT_CODE%
