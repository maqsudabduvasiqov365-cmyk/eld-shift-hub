# ELD Shift Hub

A working MVP for your exact workflow:

- **One shared work Telegram account** is used by everyone during the shift.
- **One Telegram bot** is created with BotFather.
- At shift start, the shared account chooses **who is working now** once.
- After that, a member can send only a **short text, voice note, screenshot, or document**.
- The system creates a **Quick Case** automatically and attaches the active member + shift.
- Each member may also open the **same bot from their personal Telegram** at home in **Monitor Mode**.
- You have one **Main Control Platform** in the browser for all members, shifts, case statuses, and history.
- Open cases can be handed over to the next shift. The next member sees **Incoming Handover** and taps **Take Case**.

## Architecture

```text
                    WORK OFFICE
      Shared Telegram Account (everyone uses it)
                         |
                         v
                 One Telegram Bot
                  /              \
        Quick Case input         Shift controls
    text / voice / screenshot     member / handover
                  \              /
                         v
                   Central DB
                  /          \
                 v            v
        Main Web Platform    Personal Telegrams
        manager/control      Monitor Mode at home
```

## Main workflow

1. Shared work Telegram opens the bot.
2. Tap **Start / Change Member**.
3. Select the current member. Their configured shift becomes active.
4. During work, send something simple, for example:

   `205 connection red, later check`

   Or send a voice note or screenshot.
5. The bot replies with `CASE-xxxx saved`.
6. The member continues working. No long form is required.
7. At shift end, tap **Handover Open Cases**.
8. Next shift opens **Incoming Handover** and taps **Take Case**.
9. Every change is visible in the Main Platform timeline.

## Personal Telegram / Monitor Mode

Each member sends `/whoami` from their personal Telegram. The bot returns their Telegram User ID.

In the Main Platform, add/edit the member and save that ID as `Personal Telegram User ID`.

When that member opens the same bot personally, they get Monitor Mode:

- My Cases
- All Active Cases
- Shift 1 / Shift 2 / Shift 3
- High Priority
- Handover Cases

The shared work account is the only account that creates Quick Cases.

## AI behavior

If `OPENAI_API_KEY` is configured:

- short/mixed Uzbek-English-Russian messages are converted to concise case summaries;
- truck/unit number is extracted when present;
- issue category and priority are suggested;
- screenshots can be analyzed;
- Telegram voice notes are transcribed before the case is created.

If no API key is configured, the project still works for text Quick Cases using a basic local parser. Screenshot files are stored, and voice files are stored, but voice transcription requires AI.

## Setup — easiest Windows local run

### 1. Create the Telegram bot

In Telegram, open `@BotFather`:

1. `/newbot`
2. Give the bot a name.
3. Copy the bot token.

### 2. Prepare the project

Open Command Prompt inside this folder:

```bat
copy .env.example .env
notepad .env
```

Set at least:

```env
TELEGRAM_BOT_TOKEN=YOUR_BOTFATHER_TOKEN
ADMIN_USERNAME=admin
ADMIN_PASSWORD=YOUR_STRONG_PASSWORD
```

Optional but recommended:

```env
OPENAI_API_KEY=YOUR_KEY
```

### 3. First start

Run:

```bat
run_local.bat
```

The dashboard opens at:

`http://localhost:8000`

Use the `ADMIN_USERNAME` and `ADMIN_PASSWORD` from `.env` when the browser asks for login.

### 4. Get the shared work Chat ID

Before Work Mode can be recognized, open the bot from the **shared work Telegram account** and send:

`/whoami`

It returns something like:

```text
User ID: 123456789
Chat ID: 123456789
```

Stop the app, put the Chat ID in `.env`:

```env
SHARED_WORK_CHAT_ID=123456789
```

Then start `run_local.bat` again.

### 5. Add members

Open Main Platform → **Members**.

Create each member:

- Name
- Shift 1 / Shift 2 / Shift 3
- Personal Telegram User ID (can be added after they send `/whoami`)

You can also run:

```bat
.venv\Scripts\activate
python seed.py
```

This creates sample members Aziz, Bekzod, Sardor.

## Docker deployment

For a small server/VPS:

```bash
cp .env.example .env
# edit .env
docker compose up -d --build
```

Docker Compose runs:

- PostgreSQL database
- Web dashboard
- Telegram bot

Dashboard: `http://SERVER_IP:8000`

For public production use, put the web service behind HTTPS (Caddy, Nginx, Cloudflare Tunnel, etc.) and use a strong admin password.

## Dashboard features included

- KPI cards
- Recent cases
- All cases table
- Status filters
- Shift filters
- Case timeline/history
- Set In Progress / Handover / Done
- Members management
- Personal Telegram ID linking
- Shared work-session status
- Manager can activate a member/shift from the dashboard

## Telegram features included

### Work Mode

- Start / Change Member
- Quick Case from text
- Quick Case from voice
- Quick Case from screenshot/photo
- Quick Case from document
- Active Cases
- Incoming Handover
- Take Case
- Handover Open Cases
- Shift Summary
- Done / Handover case buttons
- End Shift

### Monitor Mode

- My Cases
- All Active Cases
- Cases by shift
- High Priority
- Handover Cases
- Telegram ID helper

## Important Telegram detail

A Telegram bot sees the **shared work account** as one Telegram identity. It cannot automatically know which human employee is currently typing from that same account. That is why the member is selected once at the beginning of the shift. After selection, all Quick Cases are automatically attributed to that member until **End Shift** or **Change Member**.

## Data model

- `members` — support team members
- `work_sessions` — which member is active on the shared Telegram
- `cases` — support cases
- `case_events` — full history/timeline

## Useful next upgrades

The code is structured so these can be added later:

- permissions/roles beyond Basic Auth;
- automatic reminders for stale cases;
- AI shift summary;
- notifications based on priority/time;
- Leader ELD/Nexus ELD integration if APIs become available;
- KPI/average case resolution time;
- comments and mentions;
- search by truck, driver, company, or Case ID;
- file storage on S3/Supabase instead of local disk;
- richer charts and monthly reports.

## Security notes

- Never commit `.env`.
- Never put Telegram/OpenAI secrets in the browser JavaScript.
- Change the default admin password.
- Use HTTPS before exposing the dashboard to the internet.
- Keep database backups.

## Project structure

```text
eld_shift_hub/
├─ app/
│  ├─ bot/
│  │  ├─ handlers.py
│  │  ├─ keyboards.py
│  │  └─ main.py
│  ├─ services/
│  │  ├─ ai.py
│  │  └─ cases.py
│  ├─ web/
│  │  ├─ templates/dashboard.html
│  │  ├─ static/app.js
│  │  ├─ static/styles.css
│  │  └─ main.py
│  ├─ config.py
│  ├─ database.py
│  ├─ models.py
│  └─ schemas.py
├─ data/uploads/
├─ tests/
├─ .env.example
├─ docker-compose.yml
├─ Dockerfile
├─ requirements.txt
├─ run_local.bat
├─ run_local.sh
└─ seed.py
```

## MVP vs production

This ZIP is a complete runnable MVP/source project, not a hosted service. Telegram token, shared chat ID, member Telegram IDs, OpenAI key, domain/HTTPS, and deployment credentials are environment-specific and intentionally not hard-coded.
