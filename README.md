# GradeSender

Send student grades automatically over Gmail, from a CSV roster, with per-row
email validation, delivery tracking, and a credits system.

## How it works

1. A teacher signs in with their own Google account.
2. They upload a CSV. **Only `email` and `name` columns are required** —
   every other column is optional, and there can be any number of them,
   named anything (`Score`, `Quiz 1`, `Remarks`, `Attendance %`, etc.). They
   don't need to match any fixed template.
3. The backend validates every email address (catches typos like `,` instead
   of `.`, spaces, missing domains, etc.) and shows a preview before sending.
4. The backend auto-generates a default email subject/body listing every
   extra column found in that specific upload, and the teacher can edit it
   using `{placeholder}` syntax for any column — shown live in the UI.
5. On confirm, the backend sends one email per valid row **through that
   teacher's own Gmail account** using the Gmail API — not a shared server
   mailbox. This means students get mail that actually looks like it came
   from their teacher.
5. Each send is tracked; sent/failed/invalid counts are shown, and failed
   or invalid rows can be downloaded as a CSV.
6. One credit is deducted per **successfully sent** email. Credit purchasing
   is stubbed for later — right now every new user just gets a starting
   balance (`STARTING_CREDITS` in `.env`, default 50).

---

## Part 1 — Set up Google Cloud (do this first)

You need a Google Cloud project so your app is allowed to (a) let users sign
in with Google and (b) send Gmail on their behalf.

### 1. Create a project
1. Go to https://console.cloud.google.com/
2. Top-left project dropdown → **New Project**.
3. Name it something like `gradesender` → **Create**.

### 2. Enable the Gmail API
1. In the search bar, type **Gmail API** → open it → **Enable**.

### 3. Configure the OAuth consent screen
1. Left sidebar → **APIs & Services → OAuth consent screen**.
2. User type: **External** (unless you have a Google Workspace org and want
   to restrict it to that org, in which case pick **Internal**).
3. Fill in app name (`GradeSender`), support email, developer email.
4. **Scopes** step → **Add or remove scopes** → add:
   - `.../auth/userinfo.email`
   - `.../auth/userinfo.profile`
   - `openid`
   - `https://www.googleapis.com/auth/gmail.send`
5. **Test users** step (while the app is unpublished, only these accounts
   can log in) → add every teacher's Gmail address that will test the app.
6. Save. Your app will show an "unverified app" warning to users until you
   submit it for Google's verification — expected during development.

   > **Note on verification:** because `gmail.send` is a "sensitive" scope,
   > Google requires app verification (including a demo video and privacy
   > policy URL) before you can take this out of test mode. Budget a few
   > days for that when you're ready to launch to real users beyond your
   > test list.

### 4. Create OAuth credentials
1. Left sidebar → **APIs & Services → Credentials**.
2. **Create Credentials → OAuth client ID**.
3. Application type: **Web application**.
4. **Authorized redirect URIs** → add exactly:
   ```
   http://localhost:8000/auth/callback
   ```
   (Add your production URL here too later, e.g. `https://yourdomain.com/auth/callback`.)
5. Create → copy the **Client ID** and **Client Secret**.

### 5. Fill in your `.env`
```
cd backend
cp .env.example .env
```
Paste your Client ID and Client Secret into `.env`, then generate the two
secrets it asks for (commands are in the file's comments):
```
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---

## Part 2 — Run the app locally

### Backend & Frontend (single service)
FastAPI serves both the API and the static frontend from the same origin:

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Then open http://localhost:8000

Make sure `FRONTEND_BASE_URL` in `backend/.env` matches `http://localhost:8000` (or wherever you host the frontend if deployed separately).

### Try it
Use `sample_grades.csv` in the project root — it includes a few
intentionally broken rows (comma instead of period, a stray space) so you
can see the validation flagging work.

---

## Project structure

```
gradesender/
├── backend/
│   ├── main.py            FastAPI app: upload, preview, send, jobs
│   ├── auth.py             Google OAuth login/callback/logout
│   ├── config.py           Env var loading
│   ├── models.py           User / SendJob / SendRecord (SQLAlchemy)
│   ├── schemas.py          Pydantic request/response models
│   ├── database.py         SQLite session setup
│   ├── csv_utils.py        CSV parsing + email validation rules
│   ├── gmail_service.py    Builds Gmail API credentials, sends mail
│   ├── crypto_utils.py     Encrypts refresh tokens at rest
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── index.html
│   ├── style.css
│   └── app.js
└── sample_grades.csv
```

## Flexible CSV columns

Only `email` and `name` are required (a few header spellings are recognized
for each, e.g. `Gmail`, `Student Name`). Everything else in the CSV — any
number of columns, any names — is automatically:
- shown as its own column in the preview table,
- turned into a `{placeholder}` (e.g. `Quiz 1` → `{quiz_1}`) usable in the
  subject/body template,
- included in the auto-generated default email body.

This means two teachers can upload completely different CSV shapes (one
with `score, grade`, another with `quiz1, quiz2, quiz3, remarks`) and both
just work without any code changes.

## Email validation rules

`csv_utils.validate_email()` flags a row rather than silently sending to a
bad address. It specifically catches:
- comma instead of period (your example: `name,domain.com`)
- spaces in the address
- missing or malformed `@`
- domain missing a `.` (e.g. `gmail` with no `.com`)
- consecutive dots (`..`)
- general format mismatch

Flagged rows are shown in the preview table before sending and never
attempted — so no credits are spent on them.

## Credits system (implemented now, purchases later)

- `User.credits` starts at `STARTING_CREDITS` on first login.
- One credit is deducted **only when an email is confirmed sent** by the
  Gmail API — failed sends and invalid emails don't cost a credit.
- If a user doesn't have enough credits for the batch, sending is blocked
  up front with a clear message (no partial-send surprises).
- To add purchasing later: add a `credit_packages` table, a checkout
  endpoint (Stripe is the natural fit), and a webhook that increments
  `User.credits` on successful payment. The rest of the app doesn't need to
  change — it just reads `user.credits`.

## Notes on scaling past the MVP

- **Sending is currently synchronous** (the `/api/send` request stays open
  until every email in the batch is attempted, with a small delay between
  sends to respect Gmail API rate limits). This is fine for class-sized
  rosters (tens to low hundreds). For very large batches, move sending into
  a background worker (Celery/RQ) and have the frontend poll a job-status
  endpoint instead.
- **Preview cache is in-memory** (`_PREVIEW_CACHE` in `main.py`). Fine for a
  single server process; move to Redis or the database if you run multiple
  workers.
- **Database defaults to SQLite.** For production (e.g. Render + Neon),
  set `DATABASE_URL` in `.env` or your host environment variables to your
  PostgreSQL connection string (`psycopg2-binary` is already included, with
  `pool_pre_ping=True` for serverless Postgres).
- Gmail API has sending limits (500/day for regular Gmail accounts, higher
  for Google Workspace) — worth surfacing to users if they approach it.
