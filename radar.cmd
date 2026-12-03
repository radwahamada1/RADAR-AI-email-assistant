@echo off
rem RADAR on Windows: one command for install, start/stop, status and more.
rem   radar install    (then: radar status, radar logs, radar doctor ...; "radar help" lists all)
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\radar.ps1" %*
exit /b %ERRORLEVEL%
