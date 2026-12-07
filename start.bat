@echo off
setlocal EnableExtensions EnableDelayedExpansion
rem Bumperline for Windows: double-click this file. That's all.
rem The first time it installs Python if needed (from Microsoft's winget, or python.org), sets up everything else,
rem puts a "Bumperline" shortcut on the desktop and in the Start menu, and opens the control panel.
rem Later, use the shortcut (or this file again).
rem
rem   start.bat --console     run in this window instead, printing everything (the old way)
title Bumperline
cd /d "%~dp0"

set "CONSOLE="
set "ARGS=%*"
if /i "%~1"=="--console" (
  set "CONSOLE=1"
  set "ARGS=!ARGS:--console=!"
)

echo.
echo   Bumperline
echo   ==========
echo.

rem ---- run from inside the zip? Windows only shows the files; nothing can be saved there
echo "%~dp0" | findstr /i /c:"\AppData\Local\Temp\" >nul
if not errorlevel 1 goto :inzip

rem ---- a folder we can write to (not Program Files)
echo ok> ".write-test" 2>nul
if not exist ".write-test" goto :readonly
del ".write-test" >nul 2>nul

rem ---- Python
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
  if not errorlevel 1 goto :venvok
  echo The Python environment is damaged; setting it up again...
  rmdir /s /q ".venv" 2>nul
)
call :findpy
if not defined PY call :getpy
if not defined PY goto :nopython
echo Setting up Bumperline's Python environment (only the first time)...
%PY% -m venv .venv
if errorlevel 1 goto :novenv

:venvok
".venv\Scripts\python.exe" -c "import sys; print('Using Python ' + sys.version.split()[0])"

rem ---- packages: only (re)installed when requirements.txt changed since the last successful install
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if not errorlevel 1 goto :run
echo Installing what Bumperline needs (a few minutes the first time; needs the internet)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto :essentials
copy /y requirements.txt ".venv\requirements.installed" >nul
goto :run

:essentials
echo.
echo Some packages couldn't be installed together. Trying them one at a time
echo (Bumperline runs without the ones that fail; the control panel says which)...
for /f "usebackq eol=# tokens=*" %%p in ("requirements.txt") do ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q "%%p"
".venv\Scripts\python.exe" -c "import PIL" >nul 2>nul
if errorlevel 1 goto :pipfail

:run
if defined CONSOLE (
  echo.
  ".venv\Scripts\python.exe" broadcast.py !ARGS!
  goto :eof
)
if not exist ".venv\Scripts\pythonw.exe" (
  ".venv\Scripts\python.exe" broadcast.py --open !ARGS!
  goto :eof
)
rem Start it the way the desktop shortcut does - through Explorer - so it doesn't belong to this window:
rem closing this window (or the terminal cleaning up after it) must not stop Bumperline.
set "VIASHORTCUT="
if not defined ARGS (
  ".venv\Scripts\python.exe" broadcast.py --make-shortcuts >nul 2>nul
  if exist "%~dp0data\Bumperline.lnk" set "VIASHORTCUT=1"
)
if defined VIASHORTCUT (
  explorer.exe "%~dp0data\Bumperline.lnk"
) else (
  start "" ".venv\Scripts\pythonw.exe" broadcast.py --open !ARGS!
)
echo.
echo Bumperline is starting. Its control panel opens in a moment.
echo From now on, open it with the Bumperline shortcut on your desktop or in the Start menu.
echo This window closes by itself.
timeout /t 6 >nul
goto :eof

rem ===================================================================================== helpers
:findpy
rem a Python 3.10+ that has venv (the Microsoft Store placeholder "python" doesn't count)
set "PY="
for %%C in ("py -3.13" "py -3.12" "py -3.11" "py -3.10" "py -3" "python") do if not defined PY call :trypy %%~C
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
  if not defined PY if exist "%%~D\python.exe" call :trypy "%%~D\python.exe"
)
exit /b 0

:trypy
%* -c "import sys, venv; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=%*"
exit /b 0

:getpy
echo Python isn't installed on this computer. Installing Python 3.12 for you - this takes a few minutes...
echo.
where winget >nul 2>nul
if errorlevel 1 goto :getpy_web
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
call :findpy
if defined PY exit /b 0
:getpy_web
set "ARCH=amd64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "ARCH=arm64"
set "PYURL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-!ARCH!.exe"
set "PYEXE=%TEMP%\bumperline-python-3.12.10-!ARCH!.exe"
echo Downloading Python from python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -UseBasicParsing '!PYURL!' -OutFile '!PYEXE!' } catch { Write-Host $_; exit 1 }; $s = Get-AuthenticodeSignature '!PYEXE!'; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'Python Software Foundation') { Write-Host 'The download is not signed by the Python Software Foundation; not using it.'; Remove-Item '!PYEXE!' -ErrorAction SilentlyContinue; exit 1 }"
if errorlevel 1 exit /b 1
echo Installing Python...
"!PYEXE!" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0 Include_doc=0
del "!PYEXE!" >nul 2>nul
call :findpy
exit /b 0

rem ===================================================================================== problems
:inzip
echo It looks like this is running from inside the downloaded zip file.
echo.
echo   1. Close this window.
echo   2. Right-click the zip file and choose "Extract All...", then pick a folder such as C:\Bumperline.
echo   3. Open that folder and double-click start.bat there.
echo.
pause
goto :eof

:readonly
echo Bumperline can't save anything in this folder:
echo   %~dp0
echo Move the Bumperline folder somewhere your account can write to (for example C:\Bumperline or your
echo Documents folder - not Program Files), then double-click start.bat there.
echo.
pause
goto :eof

:nopython
echo.
echo Python couldn't be installed automatically.
echo.
echo   1. Open https://www.python.org/downloads/ and download Python 3.12 (or newer) for Windows.
echo   2. Run it and tick "Add python.exe to PATH" at the bottom of the first screen, then click Install Now.
echo   3. Double-click start.bat again.
echo.
pause
goto :eof

:novenv
echo.
echo Python is installed but couldn't set up Bumperline's environment.
echo Reinstall Python from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then try again.
echo.
pause
goto :eof

:pipfail
echo.
echo The packages Bumperline needs couldn't be installed. Check this computer's internet connection
echo (and that antivirus isn't blocking Python), then double-click start.bat again.
echo.
pause
goto :eof
