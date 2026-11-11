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
   python -m server.pgcopy --new-passwords
   ```

   This copies everything in `data/skillage.db` to Postgres. On a fresh install that is just the admin account (start empty with `python run.py --fresh` first if you've been trying out demo data); the admin then sets up departments, batches and people on the live site. It gives every account a new random password and writes the list to `data/deploy-logins.csv`. Keep that file private: it never gets uploaded. Your local database is not changed. To start over later, add `--reset`.

5. **Redeploy** so the site picks up the database:

   ```bash
   npx vercel deploy --prod --yes
   ```

   Share the `https://<project>.vercel.app` link it prints.

## Later updates

Code changes only need `npm run build` (to check the frontend builds) and then `npx vercel deploy --prod --yes`. Data entered on the live site stays in Postgres. Don't re-run `pgcopy` unless you mean to replace the live data with your local data (`--reset`).

## Starting the live site over, empty

To remove everything from the live database and keep only one admin (for example after trying it with demo data):

```bash
python -m server.fresh --email you@institute.in --name "Your Name" --institute "Your Institute"
npx vercel env pull .env.local
python -m server.pgcopy --reset --new-passwords
```

The first command makes the local database empty with one admin (a backup of the old one is kept in `data/`). The last one **replaces all live data** with it and writes the admin's new password to `data/deploy-logins.csv`. This cannot be undone on the live site, so be sure first.

## Optional settings (Vercel → Project → Settings → Environment Variables)

- `ANTHROPIC_API_KEY` turns on the Claude engine for free-form voice questions.
- `SKILLAGE_DEMO=1` shows the one-click demo logins on the live site. Only use it with demo data.
