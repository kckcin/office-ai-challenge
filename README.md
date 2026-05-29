# Meta Campaign Copilot

Agentic Meta campaign setup assistant with:

- **Creative Agent** — LLM copy + DALL-E hero image generation (with deterministic fallback)
- **Campaign Planner Agent** — LLM-generated media plan (with deterministic fallback)
- **Approval gates** — user must approve creative and plan before activation
- **Meta Marketing API** — creates campaign, ad set, ad creative, and ad
- **Persistence** — SQLAlchemy (SQLite by default, Postgres via `DATABASE_URL`)
- **Redis cache** — optional hot-session cache via `REDIS_URL`
- **Auth** — JWT login + API key (`X-API-Key`)
- **Web UI** — chat interface at `/`

## Quick start (local app + Docker Postgres/Redis)

```bash
# 1) Start infrastructure
docker compose up -d postgres redis

# 2) Run API locally (uses localhost:5432 and localhost:6379)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # already points at Docker Postgres/Redis
uvicorn src.main:app --reload
```

Verify connections: `curl http://127.0.0.1:8000/health` → `"postgres": true, "redis": true`

Or use the helper script:

```bash
chmod +x scripts/start-infra.sh
./scripts/start-infra.sh
```

### Troubleshooting: Postgres `Connection refused`

This means nothing is listening on `localhost:5432`. Check:

```bash
docker compose ps
```

Postgres must show **`0.0.0.0:5432->5432/tcp`**, not just `5432/tcp`.

Fix:

```bash
docker compose down
docker compose up -d postgres
```

If port 6379 is already used by another Redis container, either keep using it (`REDIS_URL=redis://localhost:6379/0`) or use this project's Redis on port **6380** (`REDIS_URL=redis://localhost:6380/0`).

Open:

- Web UI: `http://127.0.0.1:8000/`
- API docs: `http://127.0.0.1:8000/docs`

Default login (if auth enabled): `admin` / `admin`

## Quick start (Docker: Postgres + Redis)

```bash
cp .env.example .env
docker compose up --build
```

## Meta login (connect ad accounts)

App ID: **1000887096236243**

Meta/Facebook **requires HTTPS** for OAuth on most apps. If you see *“isn't using a secure connection”*, do **not** use `http://127.0.0.1` for login.

### Local dev with HTTPS (ngrok)

1. Start the API: `uvicorn src.main:app --reload`
2. In another terminal: `./scripts/ngrok-meta-oauth.sh` (or `ngrok http 8000`)
3. Copy the `https://….ngrok-free.app` URL from ngrok and set in `.env`:
   - `PUBLIC_BASE_URL=https://YOUR-SUBDOMAIN.ngrok-free.app`
   - `META_REDIRECT_URI=https://YOUR-SUBDOMAIN.ngrok-free.app/auth/meta/callback`
4. [Meta for Developers](https://developers.facebook.com/apps/1000887096236243/fb-login/settings/) → **Facebook Login → Settings** → **Valid OAuth Redirect URIs**: paste the same `META_REDIRECT_URI`
5. **App Domains** (Settings → Basic): add `YOUR-SUBDOMAIN.ngrok-free.app` (no `https://`)
6. Restart uvicorn, open the UI **only** via the ngrok HTTPS URL, then **Connect Meta**.

Set `META_APP_SECRET` in `.env`. Optional escape hatch for broken local-only tests: `META_OAUTH_ALLOW_INSECURE_HTTP=true` (Facebook may still block HTTP).

### Production

Use your real `https://your-domain.com` for `PUBLIC_BASE_URL`, `META_REDIRECT_URI`, and Meta redirect URIs.

### Flow

1. Web UI → sign in → **Connect Meta** → authorize → pick **Ad account** + **Facebook Page** → **Save selection**.
2. After creative/plan approvals, **Activate** publishes to the connected ad account.

API flow:

- `GET /auth/meta/login-url` — OAuth URL (authenticated)
- `GET /auth/meta/callback` — Meta redirect handler
- `GET /auth/meta/ad-accounts` / `GET /auth/meta/pages` — list options
- `POST /auth/meta/select` — `{ "ad_account_id", "page_id" }`
- `GET /auth/meta/status` — connection status

## Environment

| Variable | Purpose |
|----------|---------|
| `META_APP_ID` | Meta app ID (default `1000887096236243`) |
| `META_APP_SECRET` | App secret for OAuth |
| `META_REDIRECT_URI` | OAuth callback URL |
| `OPENAI_API_KEY` | Enables LLM creative/plan copy + DALL-E images |
| `DATABASE_URL` | `sqlite:///./data/app.db` (default) or Postgres URL |
| `REDIS_URL` | Optional session cache |
| `AUTH_ENABLED` | `true`/`false` |
| `API_KEY` | Machine auth via `X-API-Key` header |
| `JWT_SECRET`, `AUTH_USERNAME`, `AUTH_PASSWORD` | Web login |
| `META_*` | Live Meta activation |
| `PUBLIC_BASE_URL` | Public URL for generated `/media/...` images used in Meta ads |

### Creative Agent — PDP scraping (Amazon, Nykaa)

The server fetches product pages **from your machine** (not the browser). Supported:

- **Amazon** (`amazon.in`, `amazon.com`, …) — HTML scrape with product image extraction
- **Nykaa** — uses Nykaa’s public product API (HTML is bot-blocked)

Paste the full `https://` URL. If you see a DNS error (`nodename nor servname provided`), check that the API host has internet access and the URL is complete (no trailing `)` or broken copy/paste). Restart `uvicorn` after pulling scraper updates.

## Chat API

`POST /chat`

```json
{
  "message": "Hi",
  "session_id": null
}
```

Phases: `collecting_brief` → `awaiting_creative_approval` → `awaiting_plan_approval` → `ready_to_activate` → `activated`

## REST session API

Still available (auth-protected when enabled):

- `POST /sessions/start`
- `POST /sessions/{id}/creative/approval`
- `POST /sessions/{id}/plan/approval`
- `POST /sessions/{id}/activate`
- `GET /sessions/{id}`

## Architecture

```mermaid
flowchart LR
  UI[Web UI /chat] --> Orchestrator
  Orchestrator --> CreativeAgent
  Orchestrator --> PlannerAgent
  Orchestrator --> MetaClient
  CreativeAgent --> LLMService
  Orchestrator --> SQL[(Postgres/SQLite)]
  Orchestrator --> Redis[(Redis cache)]
```

## Notes

- Without `OPENAI_API_KEY`, agents use built-in fallback logic (no image file).
- Without Meta credentials, activation runs in stub mode.
- For live Meta ads with generated images, set `PUBLIC_BASE_URL` to a publicly reachable HTTPS URL (e.g. ngrok) so Meta can fetch `/media/...` assets.
