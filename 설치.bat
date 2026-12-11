@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
py -3 -I -S -B -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1
if not errorlevel 1 goto use_py
python -I -S -B -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3.8 이상을 설치하고 다시 실행해 주세요.
echo Python 설치 시 PATH 추가 옵션을 선택하거나 py 런처를 설치하세요.
set "result=1"
goto finish

:use_py
py -3 -S -B "%~dp0install.py" install %*
set "result=%errorlevel%"
goto finish

:use_python
python -S -B "%~dp0install.py" install %*
set "result=%errorlevel%"

:finish
if "%~1"=="" pause
exit /b %result%
