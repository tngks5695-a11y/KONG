@echo off
rem Course timetable generator - run on Windows (double-click).
rem First run: creates the .venv virtual environment and installs the packages, then opens the app in the browser.
cd /d "%~dp0"
if not exist .venv (
    py -3 -m venv .venv 2>nul || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --quiet --disable-pip-version-check -r requirements.txt
python -m streamlit run timetable\app.py %*
pause
