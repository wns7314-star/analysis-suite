@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
rem 현미경 정상·불량 비교 (시험판, 작업방 #404): 사진은 이 PC 안에서만 읽고 원본은 바꾸지 않습니다.
"%~dp0..\..\runtime\python.exe" -X utf8 "%~dp0..\..\run_module.py" "%~dp0compare_app.py"
if errorlevel 1 pause
