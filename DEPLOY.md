# Deploying Trait Clash for free

Frontend on **Netlify**, backend on **Render** (free web service, Docker),
database on **Neon** (free Postgres). No Redis needed: Render's free tier runs one
instance, so the backend uses the in-memory rooms backend.

```
browser ──https──▶ Netlify          (static React build)
   │
   └──wss / https──▶ Render: trait-clash-api   (FastAPI in Docker, 1 instance)
                          └──▶ Neon Postgres     (cards, loaded once at startup)
```

## What "free" means here (checked Dec 2026; limits change, re-check)

| Service | Free tier | What you'll notice |
|---|---|---|
| Render web service | 512 MB, 0.1 CPU, 750 h/month, WebSockets OK | **Sleeps after 15 min without traffic**; waking takes ~1 min. The lobby shows "Waking up the server…" and joins automatically. |
| Neon Postgres | 1 GB, 100 compute-hours/month, scales to zero after 5 min | Nothing: wakes in milliseconds. Render's health check uses `/livez`, which never touches the DB, so Neon can sleep. |
| Netlify | 300 credits/month: a production deploy costs 15, bandwidth 20 per GB | ~20 frontend deploys a month. `netlify.toml` skips the build when `frontend/` didn't change, so backend pushes cost nothing. The build is ~200 KB, so traffic is negligible. |

Not used, on purpose: Render's free Postgres (deleted after 30 days) and Render's
free Key Value (loses data on restart).

## 1. Neon: database

1. Sign up at neon.tech, create a project. Pick the region closest to your Render
   region (Render's default is Oregon, so Neon "AWS US West 2 (Oregon)").
2. Copy the **direct** connection string (not the "pooled" one), e.g.
   `postgresql://neondb_owner:...@ep-xxx.us-west-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
   Paste it as-is everywhere: the app translates `sslmode` and `channel_binding`
   for asyncpg (`backend/app/db/url.py`).
3. Create the schema and load the cards, from your laptop:

   ```bash
   cd backend
   export DATABASE_URL='postgresql://...neon.tech/neondb?sslmode=require&channel_binding=require'
   uv run alembic upgrade head
   uv run python -m scripts.seed seed/jjk_v1.json     # -> seeded 'jjk': 6 traits, 42 cards
   unset DATABASE_URL                                  # back to your local .env
   ```

   Environment variables override `.env`, so this hits Neon, not your local DB.
   Re-run the seed whenever you change `seed/jjk_v1.json` (it's idempotent), then
   restart the Render service (cards are loaded at startup).

## 2. Render: backend

1. Sign up at render.com with GitHub and allow access to the `trait-clash` repo.
2. **New → Blueprint** → pick the repo. Render reads `render.yaml` and proposes
   one free web service, `trait-clash-api`, built from `backend/Dockerfile`.
3. It asks for the two secrets (`sync: false` in `render.yaml`):
   - `DATABASE_URL`: the Neon string from step 1.
   - `ALLOWED_ORIGINS`: leave a placeholder for now, e.g. `https://example.invalid`.
     You'll set the real frontend URL in step 4.
4. Apply. The first build takes a few minutes. Then check
   `https://trait-clash-api.onrender.com/health` (your name may differ):
   `{"status":"ok","node":"render-1","postgres":"ok","redis":"not configured"}`

## 3. Netlify: frontend

1. Sign up at netlify.com with GitHub. **Add new site → Import an existing project
   → GitHub** → pick the repo.
2. Netlify reads `netlify.toml` (base `frontend`, command `npm run build`, publish
   `dist`, Node 22), so leave the build fields as detected.
3. Before the first deploy, add one environment variable (on the import screen, or
   later under **Site configuration → Environment variables**):
   - `VITE_BACKEND_URL` = `https://trait-clash-api.onrender.com` (no trailing slash)
4. Deploy. You get a URL like `https://random-name-123.netlify.app`. Rename it under
   **Site configuration → Change site name**, e.g. `trait-clash` →
   `https://trait-clash.netlify.app`.

`VITE_BACKEND_URL` is baked in at **build** time: if the Render URL changes, trigger
a new deploy (Deploys → Trigger deploy → Deploy site).

## 4. Connect them

In Render → `trait-clash-api` → Environment, set
`ALLOWED_ORIGINS=https://trait-clash.netlify.app` (your Netlify URL, no trailing slash).
Saving redeploys. This allows the frontend to read `/api/cards` (CORS) and to open
game WebSockets; any other site gets HTTP 403. Several origins: comma-separated.

Deploy previews get other URLs (`deploy-preview-7--trait-clash.netlify.app`); add
them to `ALLOWED_ORIGINS` if you want previews to connect. If you rename the site
later, update `ALLOWED_ORIGINS` too.

## 5. Play

Open the Netlify URL in two browsers (or a normal and a private window), same room,
different names. If the server was asleep, the lobby says so for about a minute.

## Updating

- Push to `main`: Render redeploys the backend automatically (`autoDeploy: true`);
  Netlify rebuilds the frontend only if something under `frontend/` changed.
- Schema changes: run `uv run alembic upgrade head` against Neon (step 1.3) before
  or right after the deploy that needs it.

## Known limits of this setup

- **One backend instance, state in memory.** A Render restart or redeploy ends
  games in progress. M4 (Redis + event replay) fixes this.
- **Cold starts.** First visitor after 15 idle minutes waits ~1 min.
- **Identity is the `user_id` in the URL.** Fine for a demo; real accounts are M5.

## Optional: Redis (multi-node mode)

To run the M3 Redis backend (e.g. to show it off, or later with more instances):
create a Redis database (Upstash or Redis Cloud free tiers), then in Render set
`ROOMS_BACKEND=redis` and `REDIS_URL=rediss://...`. The backend needs Lua scripting
(EVAL/EVALSHA) and pub/sub; check your provider supports both, then confirm
`/health` reports `"redis":"ok"`.
