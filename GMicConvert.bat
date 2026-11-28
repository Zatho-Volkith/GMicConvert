@echo off
rem Starts the GUI without a terminal window.
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw -I gmicconvert_gui.py & exit 0)
where pyw >nul 2>nul && (start "" pyw -3 -I gmicconvert_gui.py & exit 0)
echo Python 3 was not found. Install it from https://www.python.org/downloads/ and try again.
pause
