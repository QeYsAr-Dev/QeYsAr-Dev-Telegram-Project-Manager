@echo off
title Stop QeYsAr-Dev Telegram Project Manager

taskkill /FI "WINDOWTITLE eq QeYsAr-Dev Telegram Project Manager*" /T /F >nul 2>&1

echo.
echo Bot stop command sent.
echo.
pause
