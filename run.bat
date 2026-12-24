@echo off
title Azima Server
echo.
echo  Azima serveri ishga tushmoqda...
echo.

:: Eski serverni o'chirish
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000 "') do (
    taskkill /F /PID %%a >nul 2>&1
)
timeout /t 2 /nobreak >nul

:: Yangi server --reload bilan (fayl o'zgarsa avtomatik qayta yuklanadi)
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

pause
