@echo off
cd /d "%~dp0"
set "APP_LOCAL_DEMO=1"
".venv\Scripts\python.exe" -m streamlit run streamlit_app.py --server.address 127.0.0.1
pause

