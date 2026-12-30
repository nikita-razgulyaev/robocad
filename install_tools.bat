@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo Сначала запустите install.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
pip install -r tools\requirements-tools.txt
if errorlevel 1 ( echo Установка не удалась & pause & exit /b 1 )
echo.
echo Готово. Пример: python tools\rc_analyze.py ваша_деталь.stl
pause
