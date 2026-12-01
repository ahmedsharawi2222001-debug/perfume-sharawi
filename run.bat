@echo off
cd /d %~dp0
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
pip install -r requirements.txt || goto :err
python seed.py
python add_products.py
start http://127.0.0.1:5000
python app.py
:err
pause
