@echo off
cd /d "%~dp0"
if exist "..\runtime\python\pythonw.exe" set "PYW=..\runtime\python\pythonw.exe"
if not defined PYW if exist "..\.venv\Scripts\pythonw.exe" set "PYW=..\.venv\Scripts\pythonw.exe"
if not defined PYW (
  echo no python found - the package is incomplete.
  pause
  exit /b 1
)
rem Writable dirs stay inside the launcher folder: nothing lands on C:
if not exist "%~dp0data\webview" mkdir "%~dp0data\webview"
if not exist "%~dp0data\temp" mkdir "%~dp0data\temp"
start "" "%PYW%" launcher.py
