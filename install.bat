@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === RoboCAD: установка ===
set PYCMD=
py -3.12 --version >nul 2>nul && set PYCMD=py -3.12
if "%PYCMD%"=="" py -3.11 --version >nul 2>nul && set PYCMD=py -3.11
if "%PYCMD%"=="" python --version >nul 2>nul && set PYCMD=python
if "%PYCMD%"=="" (
  echo Python не найден. Установите Python 3.12 с python.org ^(галочка "Add python.exe to PATH"^) и запустите install.bat снова.
  pause
  exit /b 1
)
echo Использую: %PYCMD%
%PYCMD% -m venv .venv
if errorlevel 1 ( echo Не удалось создать окружение. & pause & exit /b 1 )
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 ( echo Установка зависимостей не удалась, см. РУКОВОДСТВО.md ^(раздел "Проблемы"^). & pause & exit /b 1 )
echo.
echo Готово! Запускайте start_robocad.bat
pause
