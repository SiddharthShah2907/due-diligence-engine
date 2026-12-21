@echo off
setlocal
cd /d "%~dp0"
title JARVIS setup
echo.
echo  ==== Setting up JARVIS ====
echo.

set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Python isn't installed yet. Installing it now with winget...
  winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
  echo.
  echo Python is installed. Close this window and double-click setup.bat again.
  pause
  exit /b 0
)

echo Using: %PY%
if not exist ".venv\Scripts\python.exe" (
  echo Creating a private Python environment...
  %PY% -m venv .venv || goto :fail
)

echo Installing the parts JARVIS needs (this takes a minute)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail

echo Creating a JARVIS shortcut on your desktop...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\JARVIS.lnk');" ^
  "$s.TargetPath = '%~dp0.venv\Scripts\pythonw.exe';" ^
  "$s.Arguments = '\"%~dp0run.py\"';" ^
  "$s.WorkingDirectory = '%~dp0';" ^
  "$s.IconLocation = '%SystemRoot%\System32\shell32.dll,43';" ^
  "$s.Description = 'Start JARVIS';" ^
  "$s.Save()"

echo.
echo  ==== All done! ====
echo  Double-click JARVIS on your desktop to start him.
echo  The first time, he'll ask for your free Gemini API key.
echo.
pause
exit /b 0

:fail
echo.
echo Something went wrong. Take a photo of the messages above and ask for help.
pause
exit /b 1
