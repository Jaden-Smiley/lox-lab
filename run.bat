@echo off
REM LOX Lab launcher: first run sets up a private Python environment, then starts the game.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11+ from python.org and tick "Add to PATH".
  pause
  exit /b 1
)
if not exist .venv (
  echo Setting up Python environment, first run only...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
streamlit run app.py
pause
