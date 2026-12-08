@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
start "FHA docs" cmd /k python scripts\serve_docs.py
start "FHA worker" cmd /k python scripts\worker.py
start "FHA app" cmd /k python -m streamlit run app.py
