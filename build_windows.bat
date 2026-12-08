@echo off
setlocal
cd /d "%~dp0"
py -m pip install --upgrade pip
py -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --name Boardly main.py
if errorlevel 1 exit /b %errorlevel%
echo.
echo Built dist\Boardly.exe
