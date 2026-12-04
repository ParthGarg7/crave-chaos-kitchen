# Deploying CRAVE — free, fully managed

Frontend on **Vercel**, backend on **Render**, PostgreSQL on **Neon**, Redis on **Upstash**.
All free tiers, automatic HTTPS, no server or domain to manage. ~30 minutes end to end.

> Why not "everything on Vercel"? The backend is a stateful FastAPI server (persistent
> Postgres pool, Redis, a background log-shipper thread, startup table creation). Vercel
> only runs stateless serverless functions, so the backend lives on Render instead.
> Vercel is perfect for the static React frontend.

```
  Browser ──► Vercel (React SPA)
                 └─ calls ─► Render (FastAPI) ──► Neon (Postgres)
                                           └────► Upstash (Redis)
```

---

## 0. Before you start

- A GitHub account with this repo (fork or your own copy).
- Accounts (all free, no credit card): [Neon](https://neon.tech), [Upstash](https://upstash.com),
  [Render](https://render.com), [Vercel](https://vercel.com). Sign up for each with your GitHub login.

You'll create the database first, then Redis, then the backend, then the frontend — because each
step needs a value from the previous one.

---

## 1. Database — Neon (Postgres)

1. [console.neon.tech](https://console.neon.tech) → **New Project**. Name it `crave`, pick a region near you.
2. On the project dashboard, open **Connect** (or "Connection string").
3. Choose the **Pooled connection** and copy the full string. It looks like:
   ```
   postgresql://USER:PASSWORD@ep-xxxx-pooler.REGION.aws.neon.tech/neondb?sslmode=require
   ```
   Keep the `?sslmode=require` on the end. **Save this as `DATABASE_URL`.**

That's it — the backend creates its own tables and seeds demo data on first boot (step 3).

## 2. Redis — Upstash

1. [console.upstash.com](https://console.upstash.com) → **Create Database** → Redis. Name it `crave`, pick a region near your Render region.
2. On the database page, find the connection section and copy the **TLS URL** (starts with `rediss://`):
   ```
   rediss://default:PASSWORD@xxxx.upstash.io:6379
   ```
   **Save this as `REDIS_URL`.**

> Redis here only holds observation logs and chaos-lab state, and the app degrades gracefully
> if it's ever unreachable — but Upstash keeps the demo at full fidelity.

## 3. Backend — Render (FastAPI)

The repo ships a Render Blueprint ([`render.yaml`](../render.yaml)) so this is almost one click.

1. [dashboard.render.com](https://dashboard.render.com) → **New** → **Blueprint**.
2. Connect your GitHub and select the `crave-chaos-kitchen` repo. Render reads `render.yaml` and
   proposes a web service named **`crave-chaos-kitchen`** on the free plan.
3. It will ask you to fill the env vars marked "sync: false". Paste:
   | Key | Value |
   |-----|-------|
   | `DATABASE_URL` | the Neon string from step 1 |
   | `REDIS_URL` | the Upstash `rediss://` URL from step 2 |
   | `CORS_ORIGINS` | `["https://crave-chaos-kitchen.vercel.app"]` *(your Vercel URL from step 4 — come back and fix if different)* |
   | `FRONTEND_URL` | `https://crave-chaos-kitchen.vercel.app` |
   `SECRET_KEY` is auto-generated; `SEED_ON_STARTUP` is pre-set to `true`.
4. **Create** and wait for the first build (a few minutes — it builds the Docker image, runs table
   creation, and seeds the demo data because `SEED_ON_STARTUP=true`).
5. When it's live, note the URL: `https://crave-chaos-kitchen.onrender.com`. Verify:
   - `/health` → `{"status":"healthy"}`
   - `/docs` → Swagger UI
   - `/api/v1/restaurants` → JSON list of restaurants (confirms seeding worked)
6. **Turn off re-seeding:** Service → **Environment** → set `SEED_ON_STARTUP` to `false` → save.
   (It's idempotent, so leaving it on isn't harmful — it just wastes a little time on each cold start.)

> No Blueprint? You can instead do **New → Web Service → from repo**, set Runtime = Docker,
> Dockerfile path `./backend/Dockerfile`, Docker context `./backend`, health check path `/health`,
> and add every env var from [`.env.render.example`](.env.render.example) yourself.

## 4. Frontend — Vercel (React/Vite)

1. [vercel.com/new](https://vercel.com/new) → import the `crave-chaos-kitchen` repo.
2. **Root Directory → `frontend`** (click Edit and pick the folder). Framework preset auto-detects **Vite**.
3. **Environment Variables** → add:
   | Key | Value |
   |-----|-------|
   | `VITE_API_BASE_URL` | `https://crave-chaos-kitchen.onrender.com` *(your Render URL, no trailing slash, no `/api`)* |
4. **Deploy.** You'll get `https://crave-chaos-kitchen.vercel.app` (or similar if the name was taken).
5. If your actual Vercel URL differs from what you put in Render's `CORS_ORIGINS` / `FRONTEND_URL`,
   go back to Render → Environment, fix those two, and save (the service restarts automatically).

Open the Vercel URL and run the full loop: log in as customer → place an order → log in as the
restaurant → accept & mark ready → log in as the driver → deliver. Demo credentials are in the README.

## 5. Keep the backend warm (optional but recommended for a resume link)

Render's free backend sleeps after 15 min idle, so a cold recruiter-click can take ~30–60s.
A free uptime pinger keeps it awake within Render's 750 free hours/month:

1. [cron-job.org](https://console.cron-job.org) (or [UptimeRobot](https://uptimerobot.com)) → sign up free.
2. Create a job that GETs `https://crave-chaos-kitchen.onrender.com/health` every **10 minutes**.
3. Done — the link stays responsive.

> Note: Render's free tier spins down on inactivity by design; a pinger is the standard free workaround.
> Only `/health` is pinged (cheap), and one always-on free service fits inside the monthly free hours.

---

## Updating a running deployment

Both Vercel and Render **auto-deploy on every push** to the connected branch (usually `main`).
Push your change and both rebuild automatically. For schema changes, the app calls
`create_all()` on boot (additive only); for a full re-seed, flip `SEED_ON_STARTUP` to `true`
for one deploy, then back to `false`.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Frontend loads but every API call fails (CORS error in console) | `CORS_ORIGINS` on Render must be a JSON array containing your exact Vercel URL (https, no trailing slash). |
| API calls 404 on the Vercel domain | `VITE_API_BASE_URL` wasn't set at build time. Set it in Vercel and **redeploy** (Vite inlines env vars at build). |
| Backend boot fails on DB connect | Make sure `DATABASE_URL` is the **pooled** Neon string and still ends with `?sslmode=require`. |
| `/api/v1/restaurants` returns `[]` | Seeding didn't run. Set `SEED_ON_STARTUP=true` and redeploy once. |
| First load after idle is slow | Expected on Render free (cold start). Add the keep-warm pinger (step 5). |

---

## Alternative: self-host the whole stack with Docker + Caddy

If you'd rather run everything on one machine (a VPS, a home server, or an Oracle Cloud Free Tier
VM), the production Compose file bundles Postgres, Redis, the backend, the built frontend, and
**Caddy** (automatic Let's Encrypt HTTPS) — only Caddy is exposed to the internet.

```bash
git clone https://github.com/ParthGarg7/crave-chaos-kitchen.git
cd crave-chaos-kitchen
cp deploy/.env.prod.example .env    # set DOMAIN, POSTGRES_PASSWORD, SECRET_KEY (openssl rand -hex 32)
docker compose -f docker-compose.prod.yml up -d --build
docker exec crave-backend python init_db.py   # seed demo data (first run only)
```

You'll need a domain (or a free [DuckDNS](https://www.duckdns.org) subdomain) with an A record
pointing at the host, and ports 80/443 open, before first boot so Caddy can obtain a certificate.
