@echo off
"%~dp0python\python.exe" "%~dp0run.py" --register-ddl
if errorlevel 1 pause
