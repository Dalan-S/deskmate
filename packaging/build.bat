@echo off
setlocal EnableExtensions
REM Builds dist\Deskmate\Deskmate.exe and installer\Deskmate-Setup-<ver>.exe (Inno Setup).
REM Usage:  packaging\build.bat          full build (includes local Whisper transcription)
REM         packaging\build.bat lite     smaller build without local Whisper (use a transcription API instead)
cd /d "%~dp0.."
set "VERSION=1.1.0"
set "LOG=%CD%\build.log"
echo Deskmate build %VERSION% > "%LOG%"

REM ---------- Python
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python not found - installing Python 3.12 with winget...
  winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements
  echo.
  echo Python was installed. Close this window and double-click Build-Installer.bat again.
  pause & exit /b 1
)

REM ---------- Inno Setup
call :find_iscc
if not defined ISCC (
  echo Inno Setup not found - installing it with winget...
  winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements
  call :find_iscc
)
if not defined ISCC (
  echo Couldn't install Inno Setup automatically. Get it from https://jrsoftware.org/isdl.php and run this again.
  pause & exit /b 1
)

echo === 1/4 Build environment ===
if not exist .build-venv %PY% -m venv .build-venv || goto :fail
call .build-venv\Scripts\activate.bat
python -m pip install --upgrade --quiet pip >> "%LOG%" 2>&1
python -m pip install --quiet pyinstaller pywebview pystray pillow pyautogui mss "soundcard>=0.4.3" numpy certifi >> "%LOG%" 2>&1 || goto :fail

set "EXTRA="
if /I not "%1"=="lite" (
  echo === 2/4 Local Whisper transcription ===
  python -m pip install --quiet faster-whisper >> "%LOG%" 2>&1 || goto :fail
  set "EXTRA=--collect-all faster_whisper --collect-all ctranslate2 --collect-all av --collect-all onnxruntime --collect-all tokenizers --collect-data huggingface_hub"
) else (
  echo === 2/4 Lite build: skipping local Whisper ===
)
REM optional: GitHub Copilot SDK (skipped quietly if it can't be installed)
python -m pip install --quiet github-copilot-sdk >> "%LOG%" 2>&1 && python -c "import copilot" >nul 2>nul && set "EXTRA=%EXTRA% --collect-all copilot"

echo === 3/4 Building Deskmate.exe (a few minutes) ===
pyinstaller --noconfirm --clean --windowed --name Deskmate ^
  --icon static\icon.ico ^
  --add-data "static;static" ^
  --add-data "deskmate\starter_skills;deskmate\starter_skills" ^
  --hidden-import deskmate.gui --hidden-import pystray._win32 ^
  --collect-submodules webview --collect-submodules deskmate --collect-all soundcard ^
  %EXTRA% ^
  run.py >> "%LOG%" 2>&1 || goto :fail

echo === 4/4 Building the installer with Inno Setup ===
"%ISCC%" /Q /DMyAppVersion=%VERSION% packaging\deskmate.iss >> "%LOG%" 2>&1 || goto :fail
echo.
echo Done!  installer\Deskmate-Setup-%VERSION%.exe
explorer installer
endlocal & exit /b 0

:find_iscc
set "ISCC="
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist %%P set "ISCC=%%~P"
exit /b 0

:fail
echo.
echo BUILD FAILED. The details are in build.log (the last lines show the error).
powershell -NoProfile -Command "Get-Content -Tail 25 '%LOG%'"
pause
exit /b 1
