@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0runtime\python;%SystemRoot%\System32;%SystemRoot%"
set "PYTHONHOME="
set "PYTHONPATH="
"%~dp0runtime\python\python.exe" -I -B -X utf8 -u app\studio.py
if errorlevel 1 pause
