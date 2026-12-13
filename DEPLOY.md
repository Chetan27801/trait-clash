# Deploying Trait Clash for free

**Netlify** (frontend) + **Render** (backend, Docker, free) + **Neon** (Postgres, free).
No Redis: Render's free tier runs one instance, so the backend uses in-memory rooms.
Card images ship with the frontend and are served by Netlify's CDN.

```
browser ──https──▶ Netlify  (React build + card images, global CDN)
   │
   └──wss / https──▶ Render: trait-clash-api  (FastAPI in Docker, 1 instance, your region)
                          └──▶ Neon Postgres   (cards, read once at startup, same region)
```

Total time: about 30–45 minutes. Do the phases in order: each one needs a value
from the previous one.

---

## Phase 0: Decide (5 min, before creating anything)

**1. Region.** Pick where most players are. Render can't move a service to another
region later (you'd create a new one), and moving a Neon project means a new project.

| Players mostly in | Render `region:` | Neon region |
|---|---|---|
| India / South-East Asia | `singapore` | AWS Asia Pacific (Singapore) `ap-southeast-1` |
| Europe | `frankfurt` | AWS Europe Central (Frankfurt) `eu-central-1` |
| US West | `oregon` | AWS US West 2 (Oregon) `us-west-2` |
| US East | `ohio` / `virginia` | AWS US East 2 (Ohio) / US East 1 (Virginia) |

Set it in `render.yaml` (`region:`, currently `oregon`).

**2. Names.** These become your URLs:
- Render service: `trait-clash-api` → `https://trait-clash-api.onrender.com`
  (if the name is taken, Render adds a suffix; use the URL it shows you)
- Netlify site: e.g. `trait-clash` → `https://trait-clash.netlify.app`

## Phase 1: Get the code onto `main` (5 min)

Render and Netlify deploy from `main`.

```bash
git add -A
git commit -m "Deploy: Render + Neon + Netlify (optional Redis, origin checks, wake-up UX)"
git push -u origin deploy-render
git checkout main && git fetch origin && git merge --ff-only origin/main
git merge --no-ff deploy-render -m "Merge deploy-render: free deployment setup"
git push origin main
```

## Phase 2: Neon, the database (10 min)

1. Sign up at neon.tech → **New project** → the region from Phase 0, Postgres 16+.
2. **Connect** → copy the **direct** connection string (turn "Connection pooling" off),
   e.g. `postgresql://neondb_owner:...@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`
   Paste it exactly as shown everywhere: the app translates `sslmode` and
   `channel_binding` for asyncpg (`backend/app/db/url.py`).
3. Create the schema and load the cards **from your laptop**:

   ```bash
   cd backend
   export DATABASE_URL='postgresql://...neon.tech/neondb?sslmode=require&channel_binding=require'
   uv run alembic upgrade head                       # -> creates the 4 tables
   uv run python -m scripts.seed seed/jjk_v1.json    # -> seeded 'jjk': 6 traits, 42 cards
   unset DATABASE_URL                                # back to your local .env
   ```

   Environment variables override `.env`, so these commands hit Neon, not your
   local database.

Keep the connection string somewhere safe (a password manager). It's a secret: never
commit it.

## Phase 3: Render, the backend (10 min + first build)

1. Sign up at render.com with GitHub; allow access to the `trait-clash` repo.
2. **New → Blueprint** → pick the repo. Render reads `render.yaml`: one free web
   service `trait-clash-api` in your region, built from `backend/Dockerfile`.
3. It asks for the two secrets:
   - `DATABASE_URL`: the Neon string from Phase 2.
   - `ALLOWED_ORIGINS`: a placeholder for now, `https://example.invalid`
     (the real Netlify URL doesn't exist yet; you set it in Phase 5).
4. **Apply.** The first Docker build takes a few minutes. Copy the service URL.
5. Check `https://trait-clash-api.onrender.com/health`:
   `{"status":"ok","node":"render-1","postgres":"ok","redis":"not configured"}`
   - `postgres` shows an error → `DATABASE_URL` is wrong, or Phase 2.3 wasn't run.
   - The service crashes at startup with "has 0 cards" → run the seed (Phase 2.3).

## Phase 4: Netlify, the frontend (10 min)

1. Sign up at netlify.com with GitHub → **Add new site → Import an existing project
   → GitHub** → pick the repo.
2. Netlify reads `netlify.toml` (base `frontend`, `npm run build`, publish `dist`,
   Node 22). Leave the build fields as detected.
3. Add one environment variable **before** deploying:
   `VITE_BACKEND_URL` = your Render URL from Phase 3, no trailing slash.
4. **Deploy.** Then **Site configuration → Change site name** → e.g. `trait-clash`
   → `https://trait-clash.netlify.app`.

`VITE_BACKEND_URL` is baked in at **build** time. If it was missing or wrong, fix it
and redeploy (Deploys → Trigger deploy → Deploy site).

## Phase 5: Connect them (2 min)

Render → `trait-clash-api` → **Environment** → set
`ALLOWED_ORIGINS` = `https://trait-clash.netlify.app` (your Netlify URL, no trailing
slash) → Save. Render redeploys.

This lets your frontend read `/api/cards` (CORS) and open game WebSockets; any other
site gets HTTP 403. Several origins: comma-separated. If you rename the Netlify site
later, update this too.

## Phase 6: Verify (5 min)

- [ ] `https://<render-url>/livez` → `{"status":"ok",...}`
- [ ] `https://<render-url>/health` → `"postgres":"ok"`
- [ ] Netlify URL → lobby shows **Server ready** (or "Waking up…" for up to a
      minute, then ready)
- [ ] Two browsers (or normal + private window), same room, different names → the
      game starts, cards show **rarity colours** (the catalog reached the browser)
- [ ] Play a round: attack → call → reveal shows on both sides
- [ ] Browser dev tools → Console: no CORS or WebSocket errors

**If the lobby stays on "Waking up" for minutes:** open the Render URL `/livez`
directly; check Render's logs. **WebSocket fails right away while `/livez` works:**
`ALLOWED_ORIGINS` doesn't exactly match the Netlify URL (scheme, no trailing slash).
**Cards have no rarity colours:** same cause, CORS on `/api/cards`.

## Phase 7: Card images (whenever you have them)

Image files live in `frontend/public/cards/` and are served by Netlify's CDN. Neon
stores only each card's `image_url`; the browser loads the file from Netlify.

1. Collect images you have the rights to (your own, commissioned, or original
   AI-generated; **no official artwork or screenshots**) in any folder, **one file
   per card, named by card id**: `satoru-gojo.png`, `ryomen-sukuna.jpg`, …
   (PNG/JPG/WebP; case, spaces and underscores don't matter). Card ids are in
   `backend/seed/jjk_v1.json`. Faces in the upper part: the crop keeps the top.
2. Convert and wire them in:

   ```bash
   cd backend
   uv run python -m scripts.add_images ~/Downloads/jjk-art --dry-run   # preview
   uv run python -m scripts.add_images ~/Downloads/jjk-art
   ```

   For each image: crop to 3:4, resize to 400×560, save as WebP (≤ ~60 KB) to
   `frontend/public/cards/<id>-<hash>.webp`, delete that card's previous file, and
   set `image_url` in `jjk_v1.json`. Misspelled names are listed as SKIPPED.
   Re-running with the same images changes nothing.
3. Write the URLs to Neon **before** pushing:

   ```bash
   export DATABASE_URL='postgresql://...neon.tech/neondb?sslmode=require&channel_binding=require'
   uv run python -m scripts.seed seed/jjk_v1.json
   unset DATABASE_URL
   ```

4. Commit and push:

   ```bash
   git add frontend/public/cards backend/seed/jjk_v1.json
   git commit -m "Card art: <which cards>"
   git push
   ```

   Netlify publishes the images; Render redeploys and its restart reloads the
   catalog from Neon (that's why step 3 comes first).
5. Check: open `https://trait-clash.netlify.app/cards/<file>.webp`, and
   `https://<render-url>/api/cards` lists the new `image_url`. In a game the card
   shows the art (hard-refresh: the catalog is cached for 5 minutes).

Replacing art later: put the new file in the folder with the same card-id name and
run step 2 again. The content hash changes, so the URL changes and nobody sees the
old cached image. Batch changes: each Netlify deploy costs 15 of 300 monthly credits.

## Day-to-day after launch

| You change | What happens / what to do |
|---|---|
| Backend code, pushed to `main` | Render redeploys automatically. Games in progress end (state is in memory). |
| Frontend code, pushed to `main` | Netlify rebuilds (only if `frontend/` changed). |
| Card stats in `jjk_v1.json` | Re-run the seed against Neon, then restart Render. |
| Database schema (new migration) | `uv run alembic upgrade head` against Neon **before** pushing the backend that needs it. |
| Render URL | Update `VITE_BACKEND_URL` in Netlify and redeploy. |
| Netlify URL | Update `ALLOWED_ORIGINS` in Render. |

## Free-tier limits (checked Dec 2026; they change, re-check)

| Service | Free tier | What you'll notice |
|---|---|---|
| Render web service | 512 MB, 0.1 CPU, 750 h/month, WebSockets OK | **Sleeps after 15 min without traffic**; waking takes ~1 min. The lobby says "Waking up the server…" and joins automatically. |
| Neon Postgres | 1 GB, 100 compute-hours/month, scales to zero after 5 min | Nothing: wakes in milliseconds. Render's health check uses `/livez`, which never touches the DB, so Neon can sleep. |
| Netlify | 300 credits/month: a production deploy costs 15, bandwidth 20 per GB | ~20 frontend deploys a month. `netlify.toml` skips builds when `frontend/` didn't change. |

Not used, on purpose: Render's free Postgres (deleted after 30 days), Render's free
Key Value (loses data on restart), Neon Object Storage for images (no CDN, 5 GB/month
egress shared with the database; worth it later for user uploads).

## Known limits of this setup

- **One backend instance, state in memory:** a Render restart or redeploy ends games
  in progress. M4 (Redis + event replay) fixes this.
- **Cold starts:** the first visitor after 15 idle minutes waits ~1 min.
- **Identity is the `user_id` in the URL:** fine for a demo; real accounts are M5.

## Later upgrades (no rework needed)

- **Redis / multi-node (M3 code is ready):** create a Redis database that supports
  Lua (EVAL/EVALSHA) and pub/sub, then set `ROOMS_BACKEND=redis` and
  `REDIS_URL=rediss://...` in Render. Check `/health` shows `"redis":"ok"`.
- **Images elsewhere** (many franchises, user uploads): object storage + CDN
  (Cloudflare R2, ImageKit, Cloudinary, or Neon Object Storage behind a CDN). Only the
  `image_url` values change; re-seed.
- **No cold starts:** Render's paid instance, or a free VM running the docker
  `cluster` profile.
