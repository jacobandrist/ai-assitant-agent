# Pi Life Assistant

A private, single-user personal dashboard with FastAPI, React/TypeScript, Tailwind, SQLite/SQLAlchemy, Recharts, and server-side OpenAI Responses integration. Runs on **127.0.0.1:8011**. Life Agent on port 8000 is independent and must not be changed.

## Local setup

Requires Python **3.11+** and Node **22+** (24 also works). From the project root:

```bash
cp .env.example .env
python3.11 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
cd frontend
npm ci
npm run build
cd ..
.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8011
```

Open **http://127.0.0.1:8011**. No AI credentials are needed for tracking or dashboard features. For AI, set `OPENAI_API_KEY` in `.env` and restart the backend. `OPENAI_MODEL` defaults to `gpt-4.1-mini`; it must support image inputs, structured outputs, and function calling. A ChatGPT subscription does not configure this server's API credentials.

For hot reload, add `--reload` to the backend command and run `npm run dev` from `frontend/`. Vite serves http://127.0.0.1:5173 and proxies `/api` to 8011. Production serves frontend and API from the same origin.

The development session may include `.python/`, `.bootstrap/`, and `.venv/` for its locally downloaded Python 3.11 runtime. These are ignored and never copied to the Pi. If already present, use `.venv/bin/python` directly.

## Use

- **Overview:** today's calories/macros, water, workout and study minutes, activity count, seven-day charts, recent timeline, and Monday–Sunday goal progress. An empty database shows real zeros, never demo records.
- **Nutrition:** log manually, take a photo, or select one. AI analysis is optional and sends the selected image to OpenAI. Review and edit portions and nutrition, then choose **Confirm & save meal**. Changing portions does not silently recalculate nutrition; edit the totals too. Canceling never saves the meal or image. Photos are saved only on confirmation, even when AI is unavailable.
- **Workouts:** log type, minutes, Chicago date/time, notes, and exercises with sets/reps/weight in **kg**. Edit/delete entries from history.
- **Activities:** switch between activity, study, and water tabs; log, edit, or delete. Water uses **ml**. Dates are always displayed in America/Chicago, regardless of your phone's timezone.
- **AI Assistant:** ask about recorded meals, workouts, studying, water, or activities. A server-side read-only tool retrieves exact totals and recent detail from SQLite. The first tool call is mandatory. Date ranges are capped at 31 days per tool call, up to four calls per response and four rounds. Details are limited to the most recent 50 records per category; totals include all matching records. Failed AI requests do not save partial chat turns.
- **Settings:** configure daily goals. Weekly goals are daily targets × 7. Goal changes apply immediately to displayed history; historical goal versions are not tracked.

History is paginated with **Load older entries**. The UI supports editing meals and all activity types; a saved meal's photo is retained on edit and removed when the meal is deleted. To replace a photo, delete/recreate that meal. HEIC is not accepted: use the camera upload or export JPEG/PNG/WebP. Uploads are limited to 8 MB and 20 million pixels; images are decoded, rotated, resized to 1600px, and re-encoded as JPEG without EXIF/GPS metadata.

All timestamps are normalized to UTC on input. Chicago calendar boundaries account for daylight saving time; weeks start Monday. The date editor rejects nonexistent or repeated DST local times rather than silently choosing an offset; API clients can submit an explicit offset for repeated times.

## Privacy and access

SQLite, confirmed photos, and chat history stay in `DATA_DIR`. AI analysis sends the selected photo to OpenAI. Chat sends the question, up to six recent messages, and the relevant date/category records returned by the tool. Photos and freeform record notes are excluded from chat retrieval. OpenAI requests use `store=False`; this does not override OpenAI's applicable processing/retention policy. Nutrition estimates are uncertain and editable.

Default protection is loopback binding plus private Tailscale access. Anyone allowed to reach this service in your tailnet can use it: restrict access using your tailnet policy. For an extra barrier, set a strong `APP_TOKEN` in the server environment. The app asks for it and keeps it in the browser's session storage, not in URLs. All API routes except minimal health are then protected, including photos. It is a single-user app, not a multi-user authentication system.

Cross-origin mutations are rejected, API responses use no-store, payloads are bounded before parsing (64 KB JSON, 9 MB multipart envelope), AI calls are limited to 10/minute per process, and production uses one worker. Provider timeouts are bounded and errors do not expose provider credentials. The app is not intended for public internet access. Never enable Tailscale Funnel or router port forwarding.

## Tests

```bash
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q
cd frontend
npm run typecheck
npm run build
npx playwright install chromium
npm run test:e2e
```

Backend tests use temporary SQLite databases and mocked OpenAI responses. Browser tests start a separate backend at port **8012**, use temporary data, and exercise the built production frontend on desktop and iPhone-sized viewports. No tests use port 8000, the Pi, or live OpenAI calls. See `VALIDATION.md` for recorded results and verification limits.

## Raspberry Pi deployment (prepared; not deployed)

Use a 64-bit Raspberry Pi OS with Python 3.11+ and Node 22+. The runtime is one Uvicorn worker, SQLite WAL, and static frontend files; Node is only needed for builds. This guide does not install or change Tailscale, existing services, or firewall rules.

1. Copy this repository to a separate directory on the Pi, e.g. `~/pi-life-assistant-src`. Do not use the Life Agent directory. Inspect the current environment first:

   ```bash
   ss -ltnp
   systemctl list-units --type=service --state=running --no-pager
   tailscale status
   tailscale serve status
   python3 deploy/check-port.py
   ```

2. Build the frontend in that checkout:

   ```bash
   cd frontend
   npm ci
   npm run build
   cd ..
   ```

3. Run the initial installer as your normal sudo-capable user:

   ```bash
   bash deploy/install-on-pi.sh
   sudoedit /etc/pi-life-assistant.env
   sudo systemctl restart pi-life-assistant
   curl --fail http://127.0.0.1:8011/api/health
   ```

   The installer checks port 8011, refuses existing application directories/services, creates only the `pi-life-assistant` account and service, and binds loopback. It uses `/opt/pi-life-assistant` for code, `/etc/pi-life-assistant.env` (root-only) for secrets, and `/var/lib/pi-life-assistant` (service-user-only) for SQLite and images. It does not stop, restart, or modify Life Agent, firewall rules, or Tailscale configuration. If initial installation fails midway, inspect the created files before retrying; it deliberately refuses to overwrite an existing installation.

4. Set up private HTTPS only after inspecting **both** current Serve mappings and listening ports. Use a free HTTPS port such as **8443** so an existing service at 443 remains intact:

   ```bash
   tailscale serve status
   ss -ltnp
   # Only if 8443 is unused in BOTH outputs:
   sudo tailscale serve --bg --https=8443 http://127.0.0.1:8011
   tailscale serve status
   ```

   Open the exact `https://<pi-name>.<tailnet>.ts.net:8443` URL reported by Serve on your Tailscale-connected iPhone/MacBook. Follow Tailscale's HTTPS enablement prompt if needed. **Do not run `tailscale serve reset` or Funnel.** Do not reuse an existing Serve port/path. `--bg` persists the mapping. See the [official Serve documentation](https://tailscale.com/docs/reference/tailscale-cli/serve).

On iPhone Safari, Share → Add to Home Screen provides standalone presentation. The manifest and service worker are included. The worker deliberately does not cache personal data; the app requires a connection and is not an offline tracker.

## Operations

```bash
sudo systemctl status pi-life-assistant --no-pager
sudo journalctl -u pi-life-assistant -n 100 --no-pager
sudo systemctl restart pi-life-assistant
sudo systemctl is-enabled pi-life-assistant
curl --fail http://127.0.0.1:8011/api/health
ss -ltnp
tailscale serve status
```

The unit starts on boot, restarts on failure, has a private temp directory, runs without root privileges, and limits writes to its own state directory. Its memory cap is 768 MB. See [systemd execution settings](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html).

For an update, first build and test the new checkout, stop **only this service**, back up data, copy only `backend/`, `frontend/dist/`, and `deploy/` into their matching `/opt/pi-life-assistant/` directories, install the new `backend/requirements.lock` into its venv, then start **only pi-life-assistant**. Never sync `.env` or data directories over the live state. Keep the previous source/build and backup for rollback. Schema version 1 is initialized transactionally and startup rejects unknown versions. Future schema changes must add an explicit migration before deployment; `create_all` is not treated as a migration engine.

Consistent backup (choose a new destination path):

```bash
sudo systemctl stop pi-life-assistant
sudo python3 /opt/pi-life-assistant/deploy/backup.py /var/lib/pi-life-assistant /var/backups/pi-life-assistant-2026-11-05
sudo systemctl start pi-life-assistant
```

Protect backups like the original personal data. To restore, stop only this service, move its current state directory aside, copy a complete backup (database and images) to `/var/lib/pi-life-assistant`, set owner `pi-life-assistant:pi-life-assistant` recursively and directory mode 700, and restart. Restore code matching the database schema version. Do not copy a live WAL database using ordinary `cp`; the backup script uses SQLite's backup API.

Troubleshooting: a 503 AI error means missing credentials, provider failure, refusal, or invalid structured output—manual logging remains available. A 401 means the configured app token is needed. A 413 means the request/photo is too large. A 422 upload error means invalid image content or excessive pixel count. A frontend 503 means `frontend/dist` is missing or `FRONTEND_DIR` is wrong. Startup port errors require inspecting 8011's owner, not killing arbitrary processes. If local health works but remote access fails, check Tailscale membership, Serve mapping, and tailnet permissions.

## Layout and API

`backend/app/models.py` contains SQLAlchemy tables; `schemas.py` contains typed Pydantic contracts; `services.py` holds CRUD/aggregation and retrieval logic; `ai.py` orchestrates structured image output and tool-based chat; `images.py` validates uploads; `security.py` applies request guards; `main.py` wires routes and same-origin frontend serving.

`/api/{meals,workouts,study,water,activities}` supports POST and paginated GET (`start`, `end`, `limit`, `offset`); `/{id}` supports full-record PUT and DELETE. `/api/dashboard?day=YYYY-MM-DD`, `/api/goals` GET/PUT, `/api/ai/meal` multipart POST (`file`), `/api/meals/confirm` multipart POST (`payload` JSON + optional `file`), `/api/meals/{id}/photo`, `/api/chat` GET/POST/DELETE, `/api/status`, and `/api/health` complete the API. `/openapi.json` exposes the generated contract; interactive docs are disabled in the private deployment.

AI implementation references: [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [image inputs](https://developers.openai.com/api/docs/guides/images-vision), and [function calling](https://developers.openai.com/api/docs/guides/function-calling).
