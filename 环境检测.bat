@echo off
setlocal
set "PATH=%~dp0runtime\python;%SystemRoot%\System32;%SystemRoot%"
set "PYTHONHOME="
set "PYTHONPATH="
set "CONDA_PREFIX="
set "CUDA_PATH="
set "VIRTUAL_ENV="
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0scripts\check_env.py" %*
set "rc=%errorlevel%"
if "%~1"=="" pause
exit /b %rc%
