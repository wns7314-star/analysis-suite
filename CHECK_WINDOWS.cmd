@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "QA_DIR=%LOCALAPPDATA%\AnalysisSuite"
if not exist "%QA_DIR%" mkdir "%QA_DIR%"
echo Running local integration checks. Please wait.
"%~dp0runtime\python.exe" -X utf8 "%~dp0checks\selfcheck.py" > "%QA_DIR%\selfcheck.txt" 2>&1
set "QA_EXIT=%ERRORLEVEL%"
type "%QA_DIR%\selfcheck.txt"
echo.
echo Log: "%QA_DIR%\selfcheck.txt"
if "%QA_EXIT%"=="0" (echo PASS) else (echo FAILED)
pause
exit /b %QA_EXIT%
