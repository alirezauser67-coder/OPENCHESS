@echo off
setlocal
cd /d "%~dp0"
title OpenChess - Local AI Chess Arena
python app.py
if errorlevel 1 (
  echo.
  echo OpenChess exited with an error. Press any key to close.
  pause >nul
)
