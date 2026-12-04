@echo off
REM PaySentry one-command start for Windows. Double-click or run: run.bat
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment...
  %PY% -m venv .venv || goto :err
)
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || goto :err
start "" http://localhost:8000
.venv\Scripts\python.exe run_server.py
goto :eof
:err
echo.
echo Could not start PaySentry. Install Python 3.10+ from python.org and try again.
pause
