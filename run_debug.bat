@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" "interview_assistant.py" > "run.log" 2>&1
echo.
echo === 程式已結束（結束代碼: %ERRORLEVEL%），最新錯誤如下 ===
type "run.log" | tail -n 30 2>nul || type "run.log"
pause