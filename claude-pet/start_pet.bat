@echo off
rem Start Claude desktop pet (no console window)
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw -I "%~dp0pet.py" & exit /b 0)
where pyw >nul 2>nul && (start "" pyw -3 -I "%~dp0pet.py" & exit /b 0)
echo pythonw.exe not found. Install Python 3.9+ from python.org and tick "Add python.exe to PATH".
pause
