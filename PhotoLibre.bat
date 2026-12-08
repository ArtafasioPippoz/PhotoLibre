@echo off
rem Launcher di PhotoLibre (tools/make_launcher.py).
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".python\PHOTOLIBRE_READY" goto runtime
if exist ".venv\Scripts\pythonw.exe" goto venv

echo First start: PhotoLibre downloads Python and its libraries into this
echo folder (a few GB). AI models are downloaded on first use.
echo An internet connection is needed and it takes a few minutes.
echo.
echo Press a key to install, or close this window to cancel.
pause >nul
if not exist ".python\python.exe" call :getpython || goto failed
".python\python.exe" install.py --runtime || goto failed

:runtime
start "" ".python\pythonw.exe" "%~dp0main.py" %*
exit /b 0

:venv
start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py" %*
exit /b 0

:getpython
set "ARCHIVE=.python-download.tar.gz"
echo Downloading Python 3.15.0 ...
curl.exe -fL --retry 3 -o "%ARCHIVE%" "https://github.com/astral-sh/python-build-standalone/releases/download/20261013/cpython-3.15.0+20261013-x86_64-pc-windows-msvc-install_only.tar.gz" || exit /b 1
set "GOT="
for /f "skip=1 delims=" %%h in ('certutil -hashfile "%ARCHIVE%" SHA256') do if not defined GOT set "GOT=%%h"
set "GOT=%GOT: =%"
if /i not "%GOT%"=="0d9950ba8c6399203e60ed6a2452fc4e8def35c83fb6da00ec815784b7887483" (
  echo The downloaded file is damaged.
  del "%ARCHIVE%"
  exit /b 1
)
if not exist .python mkdir .python
tar -xzf "%ARCHIVE%" -C .python --strip-components 1 || exit /b 1
del "%ARCHIVE%"
exit /b 0

:failed
echo.
echo The installation failed: the messages above say why.
echo Check the connection and open PhotoLibre again.
pause
exit /b 1
