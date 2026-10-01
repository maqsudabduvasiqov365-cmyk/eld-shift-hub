#!/usr/bin/env bash
set -e
[ -f .env ] || cp .env.example .env
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.web.main &
WEB_PID=$!
python -m app.bot.main &
BOT_PID=$!
trap 'kill $WEB_PID $BOT_PID 2>/dev/null || true' EXIT
wait
