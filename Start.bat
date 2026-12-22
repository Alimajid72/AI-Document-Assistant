@echo off
title AI Document Assistant
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First start: preparing the program. This takes a few minutes.
  py -3.11 -m venv .venv 2>nul || python -m venv .venv
  if errorlevel 1 goto failed
)
if not exist ".venv\ready" (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto failed
  echo ready> ".venv\ready"
)
if not exist "tessdata\osd.traineddata" ".venv\Scripts\python.exe" setup_ocr.py
if not exist ".env" copy ".env.example" ".env" >nul
echo.
echo The program opens in your browser. Close this window to stop it.
".venv\Scripts\python.exe" -m docassistant.web
if errorlevel 1 goto failed
exit /b
:failed
echo.
echo Something went wrong. Check the internet connection and the README.
pause
