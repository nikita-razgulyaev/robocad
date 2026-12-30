@echo off
chcp 65001 >nul
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo Ядро запустится, скопируйте адрес http://127.0.0.1:... в браузер.
python -m robocad gui --no-window
pause
