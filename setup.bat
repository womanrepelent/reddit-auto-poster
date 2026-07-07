@echo off
REM One-time setup: creates a virtual environment and installs all dependencies.
REM Usage: setup.bat

echo Creating virtual environment (venv)...
python -m venv venv

echo Activating virtual environment...
call venv\Scripts\activate.bat

echo Installing dependencies...
python -m pip install --upgrade pip
pip install -r requirements.txt

if not exist .env (
    echo Creating .env from .env.example - edit this with your Reddit API credentials...
    copy .env.example .env
)

echo.
echo Setup complete.
echo Next steps:
echo   1. Edit .env with your Reddit API credentials
echo   2. Edit config.yaml with your recurring posts
echo   3. Activate the venv in future sessions with: venv\Scripts\activate
echo   4. Run:  python reddit_poster.py --list
