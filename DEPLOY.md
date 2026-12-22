# Deploying to Vercel

The live site runs the same code as your local copy (the FastAPI app in `server/app.py`, served from `api/index.py`; Vercel installs `requirements.txt`). The screens are the React + TypeScript app in `web/`: on every deploy Vercel runs `npm install` and `npm run build` (set in `vercel.json`) and serves the result from `public/` on its CDN. The only difference is where data is kept: **Postgres (Neon)** instead of the local `data/skillage.db` file, because Vercel has no permanent disk.

| | Local (`python run.py`) | Vercel |
|---|---|---|
| Database | SQLite file `data/skillage.db` | Neon Postgres (`DATABASE_URL`) |
| Demo login buttons | shown | hidden |
| Passwords | demo passwords (`admin123`, …) | new random passwords (see step 4) |

## Before every deploy: build the frontend

Vercel builds the frontend itself, but build it locally first so a mistake shows up on your machine rather than in a failed deploy, and so `python run.py` shows the same version (needs Node.js 20+):

```bash
npm install
npm run build
```

## Before every deploy: upgrade the database

The database schema is versioned (`server/migrations.py`). Apply any new step to the live database yourself, so a
problem shows up on your machine rather than on the live site:

```bash
npx vercel env pull .env.local
python -m server.migrations --live --check   # lists what is pending (changes nothing)
python -m server.pgbackup --live             # a backup copy first, in data/backups/
python -m server.migrations --live           # applies it, all in one transaction (asks you to type the host name)
```

Local tools only reach the live database when you pass `--live` (the address comes from `.env.local`, through
`server/live.py`); without it they work on your local `data/skillage.db`. The tests refuse to run against a hosted
database at all.

If you forget, the first request after the deploy applies the pending steps itself (only one server instance
does it, under a lock), so the site keeps working; the command above just lets you see a failure first. Every step
keeps the database compatible with the release before it, so you can still roll a deploy back.

## Backups

`python -m server.pgbackup --live` copies the live database into a local file, `data/backups/live-<date>-<time>.db`, which
never gets uploaded. Take one before every deploy and before any bulk change. To look at a backup, run
`set SKILLAGE_DB=data\backups\live-....db` and then `python run.py`. To put one back on the live site (this replaces everything there):

```bash
python -m server.pgcopy --live --sqlite data/backups/live-....db --reset
```

`pgcopy --reset` always saves a fresh backup of the live data first and asks you to type the database's host name
before it deletes anything. Neon also keeps its own restore history (7 days on the Launch plan).

## One-time setup

1. **Sign in to Vercel** (in this folder):

   ```bash
   npx vercel login
   ```

2. **Create the project** with a first deploy:

   ```bash
   npx vercel deploy --prod --yes
   ```

   The site shows "The database is not reachable" until step 3 is done.

3. **Add a database.** In the Vercel dashboard, open the project → **Storage** → **Create Database** → **Neon** (free plan) → connect it to this project for all environments. This adds `DATABASE_URL` to the project's environment variables.

4. **Copy your data in and set new passwords** (from this folder):

   ```bash
   npx vercel env pull .env.local
   pip install -r requirements.txt
   python -m server.pgcopy --live --new-passwords
   ```

   This copies everything in `data/skillage.db` to Postgres. On a fresh install that is just the admin account (start empty with `python run.py --fresh` first if you've been trying out demo data); the admin then sets up departments, batches and people on the live site. It gives every account a new random password and writes the list to `data/deploy-logins.csv`. Keep that file private: it never gets uploaded. Your local database is not changed. To start over later, add `--reset`.

5. **Redeploy** so the site picks up the database:

   ```bash
   npx vercel deploy --prod --yes
   ```

   Share the `https://<project>.vercel.app` link it prints.

## Later updates

Code changes need `npm run build` (to check the frontend builds), the database upgrade above, and then `npx vercel deploy --prod --yes`. Data entered on the live site stays in Postgres. A nightly job (02:00 India time) also pre-computes every batch's scores, so the first visitors of the day don't wait. Don't re-run `pgcopy` unless you mean to replace the live data with your local data (`--reset`).

## Starting the live site over, empty

To remove everything from the live database and keep only one admin (for example after trying it with demo data):

```bash
python -m server.fresh --email you@institute.in --name "Your Name" --institute "Your Institute"
npx vercel env pull .env.local
python -m server.pgcopy --live --reset --new-passwords
```

The first command makes the local database empty with one admin (a backup of the old one is kept in `data/`). The last one **replaces all live data** with it and writes the admin's new password to `data/deploy-logins.csv`. It first saves a backup of the live data in `data/backups/` and asks you to confirm with the database host name.

## Required for QR attendance

Add `ATTENDANCE_QR_SECRET` (Vercel → Project → Settings → Environment Variables, Production) before deploying QR
attendance: a random value of at least 32 characters that signs the QR codes. Make one with

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep it private and don't change it while a class is scanning (codes on screen stop working). Without it, QR
attendance answers "not set up" on the live site; everything else keeps working. Locally a secret is made for you in
`data/qr-secret.txt`.

## Undoing a database step

Steps 6 and 7 (QR attendance) can be undone. Deploy the earlier code first, take a backup, then:

```bash
python -m server.migrations --live --rollback-to 5
```

This removes the QR tables (sessions, scans, rejected scans, registered phones) and the `method` and `session_id`
columns of `attendance`. Attendance taken by hand is kept as it is; the daily rows that QR sessions wrote stay as
ordinary attendance rows. Everything else stored by those steps is lost, so only do it to go back to the earlier release.

## Optional settings (Vercel → Project → Settings → Environment Variables)

- `ANTHROPIC_API_KEY` turns on the Claude engine for free-form voice questions.
- `SKILLAGE_DEMO=1` shows the one-click demo logins on the live site. Only use it with demo data.
- `SENTRY_DSN` sends every server error to Sentry (sentry.io, free plan) with its reference code, so you hear about errors without reading logs. Request bodies, cookies, user details and variable values are never sent.
