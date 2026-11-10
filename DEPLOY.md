# Deploying to Vercel

The live site runs the same code as your local copy. The only difference is where data is kept: **Postgres (Neon)** instead of the local `data/skillage.db` file, because Vercel has no permanent disk.

| | Local (`python run.py`) | Vercel |
|---|---|---|
| Database | SQLite file `data/skillage.db` | Neon Postgres (`DATABASE_URL`) |
| Demo login buttons | shown | hidden |
| Passwords | demo passwords (`admin123`, …) | new random passwords (see step 4) |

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
   pip install "psycopg[binary]"
   python -m server.pgcopy --new-passwords
   ```

   This copies everything in `data/skillage.db` (people, batches, scores, referrals, …) to Postgres. It gives every account a new random password and writes the list to `data/deploy-logins.csv`. Keep that file private: it never gets uploaded. Your local database is not changed. To start over later, add `--reset`.

5. **Redeploy** so the site picks up the database:

   ```bash
   npx vercel deploy --prod --yes
   ```

   Share the `https://<project>.vercel.app` link it prints.

## Later updates

Code changes only need `npx vercel deploy --prod --yes`. Data entered on the live site stays in Postgres. Don't re-run `pgcopy` unless you mean to replace the live data with your local data (`--reset`).

## Optional settings (Vercel → Project → Settings → Environment Variables)

- `ANTHROPIC_API_KEY` turns on the Claude engine for free-form voice questions.
- `SKILLAGE_DEMO=1` shows the one-click demo logins on the live site. Only use it with demo data.
