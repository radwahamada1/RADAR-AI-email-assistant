@echo off
rem Double-click to install RADAR (the same as typing "radar install" in this folder).
rem With the zip from "radar share" it asks no questions.
title Installing RADAR
cd /d "%~dp0"
call "%~dp0radar.cmd" install
echo.
echo You can close this window now.
pause
