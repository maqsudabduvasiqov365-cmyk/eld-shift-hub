@echo off
if not exist .env copy .env.example .env
if not exist .venv python -m venv .venv
call .venv\Scripts\activate
python -m pip install -r requirements.txt
start "ELD Dashboard" cmd /k "call .venv\Scripts\activate && python -m app.web.main"
start "ELD Telegram Bot" cmd /k "call .venv\Scripts\activate && python -m app.bot.main"
echo Dashboard: http://localhost:8000
