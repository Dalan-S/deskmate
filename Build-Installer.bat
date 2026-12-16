@echo off
title Build Deskmate installer
REM Double-click to build installer\Deskmate-Setup.exe (installs Python and Inno Setup with winget if needed).
call "%~dp0packaging\build.bat" %*
