@echo off
title QeYsAr-Dev Telegram Project Manager
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Virtual environment not found.
    echo.
    pause
    exit /b 1
)

if not exist ".env" (
    echo.
    echo .env file not found.
    echo.
    pause
    exit /b 1
)

echo.
echo Starting QeYsAr-Dev Telegram Project Manager...
echo.

".venv\Scripts\python.exe" -m bot.main

echo.
echo Bot stopped.
pause
