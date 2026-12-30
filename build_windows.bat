@echo off
rem Builds dist\CodieTelegramBot.exe
cd /d "%~dp0"
if not defined PYTHON set PYTHON=py -3
%PYTHON% -m venv build\venv-windows || exit /b 1
build\venv-windows\Scripts\python -m pip install --quiet --upgrade --upgrade-strategy eager ".[build]" || exit /b 1
build\venv-windows\Scripts\python -m PyInstaller --noconfirm --clean --windowed --onefile --name CodieTelegramBot --specpath build --icon "%CD%\assets\icon.ico" --add-data "%CD%\assets\icon.png:assets" codie_gui.py || exit /b 1
dir dist
