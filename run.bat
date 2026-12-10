@echo off
title SA Home Affairs - Asylum Seeker Management System
color 0A
echo.
echo ============================================================
echo   REPUBLIC OF SOUTH AFRICA
echo   DEPARTMENT OF HOME AFFAIRS
echo   Asylum Seeker Management System v2.0
echo ============================================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python from https://python.org
    pause
    exit /b 1
)

:: Install dependencies
echo [1/3] Installing dependencies...
pip install -r requirements.txt -q

:: Initialize database
echo [2/3] Initializing database...
python database.py

:: Start server
echo [3/3] Starting server...
echo.
echo ============================================================
echo   System is RUNNING at: http://127.0.0.1:5000
echo   Open your browser and go to: http://localhost:5000
echo   Press Ctrl+C to stop the server
echo ============================================================
echo.
python app.py
pause
