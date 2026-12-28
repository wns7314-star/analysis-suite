@echo off
setlocal
py -3.12 "%~dp0tools\build_windows.py" --product RunTAT %*
exit /b %ERRORLEVEL%
