@echo off
title AIM-T Coverage - ATM Refresh
python "%~dp0atm_refresh_server.py"
if errorlevel 1 pause
