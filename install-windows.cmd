@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
py.exe -3 -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
if not errorlevel 1 goto use_py
python.exe -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3.9 or later is required. Install Python and reopen this file.
set "rc=1"
goto finish
:use_py
py.exe -3 -I -X utf8 "%~dp0install.py" %*
set "rc=%errorlevel%"
goto finish
:use_python
python.exe -I -X utf8 "%~dp0install.py" %*
set "rc=%errorlevel%"
:finish
if "%~1"=="" if not "%rc%"=="0" pause
exit /b %rc%
