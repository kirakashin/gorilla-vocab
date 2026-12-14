@echo off
rem Builds dist\Gorilla\ and dist\Gorilla-<version>-win64.zip (see build.py)
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python build.py
