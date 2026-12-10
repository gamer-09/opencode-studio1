@echo off
rem OpenCode Studio — no install required.
rem Runs the GUI for the folder you are currently in.
setlocal
python "%~dp0run.py" %*
if errorlevel 1 pause
