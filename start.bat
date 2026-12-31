@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python -m localmail) else (py -3 -m localmail)
pause
