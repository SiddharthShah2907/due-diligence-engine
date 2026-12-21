@echo off
rem Starts JARVIS with a visible console (useful if something goes wrong).
cd /d "%~dp0"
".venv\Scripts\python.exe" run.py
pause
