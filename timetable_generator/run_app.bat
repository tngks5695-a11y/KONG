@echo off
rem Course timetable generator - Windows launcher. Double-click this file.
rem Windows package (has the "python" folder): runs the bundled Python, nothing to install.
rem Source package: the first run makes .venv with the installed Python 3.11+ and installs the packages.
title Timetable generator
cd /d "%~dp0"
if not exist "timetable\app.py" goto notextracted
if exist "python\python.exe" goto bundled
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv 2>nul
if not exist ".venv\Scripts\python.exe" python -m venv .venv 2>nul
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
".venv\Scripts\python.exe" -X utf8 -m streamlit run timetable\app.py %*
pause
exit /b

:bundled
echo Starting the timetable generator. The browser opens by itself in a moment.
echo The first start can take up to a minute. Close this window to quit the app.
"python\python.exe" -E -s -X utf8 -m streamlit run timetable\app.py %*
pause
exit /b

:notextracted
echo Extract the zip file first: right-click it, choose "Extract All",
echo then double-click run_app.bat inside the extracted folder.
pause
exit /b 1

:nopython
echo Python 3.11 or newer is needed: https://www.python.org/downloads/
echo Or use the Windows package, which already includes Python.
pause
exit /b 1
