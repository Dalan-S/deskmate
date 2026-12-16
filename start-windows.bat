@echo off
title Deskmate setup
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10+ is required. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^), then run this again.
  pause
  exit /b 1
)
%PY% -c "import webview, pystray, pyautogui, PIL, mss, soundcard, numpy" >nul 2>nul || (
  echo Installing Deskmate's desktop-window packages ^(one time^)...
  %PY% -m pip install --user --quiet --disable-pip-version-check pywebview pystray pyautogui pillow mss "soundcard>=0.4.3" numpy
)
%PY% -c "import webview" >nul 2>nul || (
  echo.
  echo Could not install the desktop window package ^(pywebview^). Opening Deskmate in your browser instead.
  %PY% run.py --browser
  pause
  exit /b 0
)
REM One-time: Desktop + Start Menu shortcuts with the Deskmate icon
if not exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Deskmate.lnk" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$w=New-Object -ComObject WScript.Shell; $exe=(Get-Command pythonw -ErrorAction SilentlyContinue).Source; if(-not $exe){$exe=(Get-Command pyw -ErrorAction SilentlyContinue).Source}; foreach($p in @([Environment]::GetFolderPath('Desktop'),(Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))){ $l=$w.CreateShortcut((Join-Path $p 'Deskmate.lnk')); $l.TargetPath=$exe; $l.Arguments='\"%~dp0run.py\"'; $l.WorkingDirectory='%~dp0'; $l.IconLocation='%~dp0static\icon.ico'; $l.Description='Deskmate - local AI coworker'; $l.Save() }" >nul 2>nul && echo Added Deskmate shortcuts to your Desktop and Start Menu.
)
REM Launch without a console window. Deskmate lives in the tray; right-click its icon to quit.
where pyw >nul 2>nul && ( start "" pyw -3 run.py & exit /b 0 )
where pythonw >nul 2>nul && ( start "" pythonw run.py & exit /b 0 )
%PY% run.py
