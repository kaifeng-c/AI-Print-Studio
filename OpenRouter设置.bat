@echo off
setlocal
set "PATH=%~dp0runtime\python;%SystemRoot%\System32;%SystemRoot%"
set "PYTHONHOME="
set "PYTHONPATH="
set "CONDA_PREFIX="
set "CUDA_PATH="
set "VIRTUAL_ENV="
"%~dp0runtime\python\python.exe" -I -B -X utf8 -u "%~dp0app\router_config.py" %*
set "rc=%errorlevel%"
if not defined PRINT_NO_PAUSE pause
exit /b %rc%
