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

- **Overview:** WHOOP estimated calories burned (when available), sleep performance, workout minutes with cycle strain, focus time, food intake in “On your plate,” recent activity, 7/14/30-day charts, and weekly/monthly goal progress. Food intake and energy burned remain separate. Hydration remains in Activities and goal progress. An empty database shows real zeros, never demo records.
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

For an update, first build and test the new checkout, stop **only this service**, back up data, copy only `backend/`, `frontend/dist/`, and `deploy/` into their matching `/opt/pi-life-assistant/` directories, install the new `backend/requirements.lock` into its venv, then start **only pi-life-assistant**. Never sync `.env` or data directories over the live state. Keep the previous source/build and backup for rollback. Schema version 2 uses an explicit additive migration from version 1, with a SQLite backup before upgrade. Startup rejects unknown versions. Future schema changes require another explicit migration; existing tables are never dropped or recreated.

Consistent backup (choose a new destination path):

```bash
sudo systemctl stop pi-life-assistant
sudo python3 /opt/pi-life-assistant/deploy/backup.py /var/lib/pi-life-assistant /var/backups/pi-life-assistant-2026-11-05
sudo systemctl start pi-life-assistant
```

Protect backups like the original personal data. To restore, stop only this service, move its current state directory aside, copy a complete backup (database, images, and inbox-files) to `/var/lib/pi-life-assistant`, set owner `pi-life-assistant:pi-life-assistant` recursively and directory mode 700, and restart. Restore code matching the database schema version. Do not copy a live WAL database using ordinary `cp`; the backup script uses SQLite's backup API.

Troubleshooting: a 503 AI error means missing credentials, provider failure, refusal, or invalid structured output—manual logging remains available. A 401 means the configured app token is needed. A 413 means the request/photo is too large. A 422 upload error means invalid image content or excessive pixel count. A frontend 503 means `frontend/dist` is missing or `FRONTEND_DIR` is wrong. Startup port errors require inspecting 8011's owner, not killing arbitrary processes. If local health works but remote access fails, check Tailscale membership, Serve mapping, and tailnet permissions.

## Layout and API

`backend/app/models.py` contains SQLAlchemy tables; `schemas.py` contains typed Pydantic contracts; `services.py` holds CRUD/aggregation and retrieval logic; `ai.py` orchestrates structured image output and tool-based chat; `images.py` validates uploads; `security.py` applies request guards; `main.py` wires routes and same-origin frontend serving.

`/api/{meals,workouts,study,water,activities}` supports POST and paginated GET (`start`, `end`, `limit`, `offset`); `/{id}` supports full-record PUT and DELETE. `/api/dashboard?day=YYYY-MM-DD&days=7` accepts chart ranges of 7, 14, or 30 days and returns calendar-month totals as well as weekly totals. `/api/goals` GET/PUT, `/api/ai/meal` multipart POST (`file`), `/api/meals/confirm` multipart POST (`payload` JSON + optional `file`), `/api/meals/{id}/photo`, `/api/chat` GET/POST/DELETE, `/api/status`, and `/api/health` complete the API. `/openapi.json` exposes the generated contract; interactive docs are disabled in the private deployment.

AI implementation references: [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [image inputs](https://developers.openai.com/api/docs/guides/images-vision), and [function calling](https://developers.openai.com/api/docs/guides/function-calling).

## Phase 2 — Knowledge OS and Universal Inbox

Development remains **local on the MacBook, port 8011**. No Raspberry Pi access or deployment is part of Phase 2. Existing nutrition, workouts, activities, goals, chat, and their records are preserved.

### Start the updated application locally

From `/Users/jacobandrist/ai-assistant-agent`:

```bash
# The existing virtual environment and dependencies are sufficient; no new packages.
cd frontend
npm run typecheck
npm run build
cd ..
.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8011 --no-access-log
```

If the previous Pi Life process is already using 8011, stop **that verified local process only** (Ctrl-C in its terminal), then run the command above. Do not run a second server on an alternate production port, kill arbitrary processes, or touch port 8000. The test server remains isolated on 8012.

### Screens and routes

| Screen | Route / location |
| --- | --- |
| Universal capture and conversation | `http://127.0.0.1:8011/#inbox` → Conversation |
| Tasks / due tasks, Ideas, Wishlist | Inbox tabs |
| Cross-section search | Inbox → Search |
| Knowledge Library | `http://127.0.0.1:8011/#knowledge` |
| Resource detail | `http://127.0.0.1:8011/#knowledge/<resource-id>` |
| Domains, nested topics, locks, merges | Knowledge → Topics |
| Goal-based collections | Knowledge → Collections |
| Continue learning, rediscovery, progress | Knowledge → Learn |
| Due spaced reviews | Knowledge → Review |
| Existing assistant, now knowledge-aware | `http://127.0.0.1:8011/#ai-assistant` |

All eight navigation sections remain available. On narrow phones, swipe the bottom navigation horizontally to reach the remaining sections. Resource links survive refresh.

### Capture and route

Send text, a URL, one JPEG/PNG/WebP image, or one UTF-8 plain text document. Images use the existing 8 MB / 20-million-pixel checks and are sanitized to JPEG; text documents are capped at 256 KB. Original message text, attachment names, sanitized image/text content, and timestamps are retained in Inbox. This preserves the original capture even when routing changes; photo metadata is deliberately stripped, not preserved byte-for-byte.

A capture is committed **before** AI is called. The client reuses a submission key on retries; the database enforces uniqueness and rejects reuse with different content. Sending identical text as an intentional new message creates a new capture. Duplicate confirmation requests cannot create duplicate logs. Inbox messages are paginated in groups of 30 in the UI.

“Ask AI to sort” uses validated structured classification. With no key, the original capture remains saved and a helpful error appears; choose a destination manually. Multiple/ambiguous requests ask for clarification or manual destination selection. Supported routing includes Knowledge, Tasks, Ideas, Wishlist, all existing log types, and chat. Automatic routing is limited to safe captures. The AI has no purchase, delete, merge, or scheduling tool.

- Ideas, tasks, wishlist items, and Knowledge resources retain their source Inbox ID.
- **All health/activity logs require editable confirmation**, including meal nutrition. The original photo can already exist as an Inbox attachment, but no meal record/photo copy is created until confirmation.
- Tasks created by routing are **unscheduled**. Set an explicit Chicago due date/time in the Task editor. The due/overdue list is in-app only; there are no scheduled phone notifications.
- Correcting a saved capture requires confirmation and archives its former destination. The original message and classification events remain. Returning to a previous safe destination reuses its original record. Already-confirmed logs must be edited/deleted in their existing section; recapture if another log is needed.
- Deleted organizer items and archived Knowledge resources have “Show deleted/archived” views and restore actions. Inbox originals are retained rather than silently deleted.
- Inbox questions use actual activity and knowledge retrieval. The last three answered Inbox exchanges provide conversational context. Chat cannot mutate data or claim a save operation.

### Knowledge, organization, and evidence

Resources have a title, URL, source type, capture notes, supplied source text, personal notes, timestamps, learning status, and many-to-many topics/tags/collections. Domains are user-created broad areas. Topics can nest; cycles are rejected. Resources have one identity even when assigned to several topics and collections.

Search uses SQLite FTS5 for title/source/capture/personal-note text and matching topic/tag/concept names, without embeddings or an external index. Common question filler words are omitted; meaningful words are OR-matched. Search is bounded to 100 resources, organizer lists to 200, and AI retrieval to 12 resource excerpts and 20 organizer items. These are a lightweight first implementation, not an exhaustive semantic search engine. An archived item is excluded from normal retrieval.

**Public article links saved through Inbox are imported automatically when readable.** After saving the original capture and Knowledge resource, the server attempts a credential-free HTTP(S) fetch outside the database transaction. It accepts HTML/plain text, prefers article/main text, removes scripts/navigation/hidden content, and stores at most 30,000 characters. The original URL and capture notes remain unchanged. Source text is indexed by existing search and available to learning and citation retrieval. Extraction uses no AI; imported articles stay local until you request analysis, learning, or a question that retrieves their content. A request to the public website discloses the server's IP and the requested URL to that site.

The reader validates every redirect and DNS answer, rejects private/reserved/multicast destinations, pins the validated IP while retaining HTTPS certificate/hostname checks, and uses no cookies, authentication, environment proxies, or referrer. Limits: 8-second network deadline, 1 MiB response, three redirects, four concurrent DNS lookups, bounded HTML nesting. It does not execute JavaScript or fetch subresources. No authentication/platform restrictions are bypassed. TikTok, Instagram and YouTube links remain bookmarks; unavailable, oversized, unsupported, or unreadable pages show a fallback to open the resource and add a note or paste a transcript. Generic HTML extraction is best-effort: review the imported source for missing content or boilerplate.

Import runs once when an Inbox resource is first created. Retrying a save or correcting back to an existing resource does not refetch or duplicate it. Manually supplied/attached text takes precedence, and edits during extraction prevent the import from overwriting the resource. Existing topics, tags, collections, notes, titles and raw links are preserved. Direct Knowledge quick-capture remains manual. Uploaded text documents become source text when routed to Knowledge (first 30,000 characters; the full original remains attached).

When AI sorting routes a capture with supplied text to Knowledge, it also attempts source analysis and suggests organization. For manual resources or retries, use **Analyze source text**. Existing topics are preferred; suggested tags/new topics await approval. AI never renames, deletes, merges, or moves established topics. Topic locks block merges. Manual rename/move is explicit; child/resource assignments must be moved before an empty topic can be archived. Merge confirmation archives the source topic and moves assignments; Undo restores the snapshot only if assignments have not changed since the merge.

Resource detail separates:

1. Supplied source text and source claims.
2. AI summary and explanation (editable).
3. Evidence/uncertainty, explicitly **not independently verified**.
4. Your notes and experiences.

Shared concept labels link resources through a join table, preserving source references. Relatedness and repeated claims do **not** imply truth or consensus. Editing source text clears its stale AI analysis and concept associations. Summaries, explanations, claims, uncertainty, and concept labels can be edited. Approve/reject topic/tag suggestions separately.

“Ask your library” retrieves actual saved resources and returns validated resource IDs with clickable citations. The general AI Assistant also has a read-only knowledge/organizer search tool and cites resource titles/IDs in its text. Neither may summarize missing source content. Model factual accuracy and live performance remain unverified; citations identify stored sources, not independently verified facts.

### Learn and Review

From a resource with supplied text, generate **Understand**, **Recall**, **Apply**, or **Review** material. The first implementation creates a short explanation, one recall question with a revealable suggested answer, and a practical exercise, and stores the session. It does not generate medical treatment or financial prescriptions. Previous sessions remain available.

Progress is explicit: Saved → Explored → Understood → Practiced → Reviewed. Merely opening a resource or generating a session changes no progress. Review attempts store your answer and self-rating; “Again” schedules 1 day, “Needs practice” 3 days, and “Comfortable” at least 7 days, doubling subsequent comfortable intervals up to 90 days. There is no forced streak, automatic task creation, or claim that AI grading proves understanding. Learn Today shows continue-learning items, due reviews, older resources to rediscover, and status counts over its bounded 200-resource view.

### Migration and persistence

`backend/app/database.py` contains migration **002**, guarded by SQLite `PRAGMA user_version`. On a version-1 database, startup first makes `DATA_DIR/assistant.sqlite3.pre-v2.bak` using SQLite's backup API (including committed WAL data). It then applies a single transaction that creates the Phase 2 tables, association indexes, FTS5 table, and synchronization triggers and changes `user_version` to 2. Existing version-1 tables and records are not modified or recreated. Repeated startup is a no-op migration. Unknown newer versions fail closed. Fresh databases initialize version 1 then apply migration 2.

Added tables: `inbox_messages`, `inbox_attachments`, `intent_events`, `domains`, `topics`, `tags`, `collections`, `concepts`, `resources`, `resource_topics`, `resource_tags`, `resource_collections`, `resource_concepts`, `organizer_items`, `topic_merges`, `learning_sessions`, and `review_attempts`, plus the `resource_search` FTS index. `organizer_items.kind` keeps Tasks, Ideas, and Wishlist logically distinct with independent lists and fields.

Confirmed meal photos remain in `DATA_DIR/images`; Inbox files live in `DATA_DIR/inbox-files`. Both are outside the build tree. The backup utility now includes both directories. Keep the pre-v2 database backup and matching old source if rollback is necessary; there is no destructive automatic downgrade. Restoring that backup would discard **new** Phase 2 data, so take a current full backup before any rollback. Normal startup never resets SQLite.

New endpoints inherit the existing token, same-origin write, request-size, and AI-rate-limit guards. Attachment downloads require the same access token. OpenAI calls use validated structured outputs, bounded input, `store=False`, and server-side credentials. Source text is untrusted data, never executable instructions. Classification sends your message; Knowledge analysis sends supplied text and topic names; library chat sends retrieved excerpts and selected records; learning sends the selected resource text. Photos are only sent on explicit meal analysis. The only automatic third-party content request is the bounded article fetch on initial Inbox-to-Knowledge capture.

### Deliberately deferred / first-implementation limits

- JavaScript-rendered pages, authenticated/paywalled content, video download/transcription, screenshot OCR, PDF ingestion, and analysis of image-only Knowledge captures. PDF uploads are rejected with a supported-format error; keep a link and add accessible text/screenshots instead.
- Natural-language due-time resolution. Every routed reminder is unscheduled until edited; missing times are never invented.
- Sophisticated interest recommendations, semantic embeddings, cross-resource synthesized curricula, automatic quiz grading, and concept-level scheduling. Current learning/review is resource-based, and shared concepts use normalized names.
- Multi-attachment messages and multi-action execution from one message. Ambiguous/multiple intents can be clarified and captured separately.
- Topic merge undo is exposed immediately after a merge; the API/audit record remains available after reload. It refuses stale undo rather than overwriting later edits.
- Browser notification delivery, all excluded integrations, and Raspberry Pi deployment remain out of scope.

The result is a usable Inbox/Knowledge/organizer/learning foundation, not a claim that every advanced feature in the Phase 2 brief is complete. See `VALIDATION.md` for the exact tested scope.


## Plain-language logging

Open **Log activity**, **Log workout**, **Log study**, or **Log water**, type a sentence in **Describe what you did**, and choose **Fill in details**. For example:

- `I worked out for 43 minutes`
- `Studied cybersecurity for 45 minutes yesterday at 6 pm`
- `I ran for 1 hour and 5 minutes 2026-07-04 at 18:30`
- `I drank 500 ml water`

The server sets the current America/Chicago time by default. Today, yesterday, explicit ISO dates and AM/PM or 24-hour clock times are supported. Date-only overrides retain the current clock time. Ambiguous dates/times and missing or repeated daylight-saving times require clarification. Review/edit the generated form and save; drafting alone creates no records. Common phrases are parsed locally without AI. For other activity wording, the configured OpenAI provider receives only your sentence, with validated structured output. Meals still require their existing nutrition confirmation flow. New drafts use `/api/ai/log-draft`; existing record-editing and Inbox confirmation flows remain unchanged.

## WHOOP connection (local development)

The integration implements WHOOP's official v2 API and OAuth authorization-code flow. **Live WHOOP authorization has not been verified.** You must configure your developer app before connecting:

1. Create an app in the [WHOOP developer dashboard](https://developer-dashboard.whoop.com/). See [official OAuth requirements](https://developer.whoop.com/docs/developing/oauth/) and [v2 API reference](https://developer.whoop.com/api/).
2. Register an HTTPS callback on this MacBook's private Pi Life origin, ending in `/whoop/callback`, for example `https://YOUR-MAC.YOUR-TAILNET.ts.net/whoop/callback`. Use your actual registered hostname and port. WHOOP documents HTTPS callbacks; the plain `http://127.0.0.1:8011` URL is not sufficient for this connection. No Tailscale Serve, proxy, firewall or Pi configuration is changed by this implementation. Arrange a private HTTPS origin before connecting; do not expose Pi Life publicly.
3. Set `WHOOP_CLIENT_ID`, `WHOOP_CLIENT_SECRET`, and `WHOOP_REDIRECT_URI` in the server `.env`. Keep secrets out of chat and the browser. Grant `read:recovery`, `read:sleep`, `read:cycles`, `read:workout`, and `offline` for refresh access.
4. Restart the verified local Pi Life process using `.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8011 --env-file .env --no-access-log`. Disable URL/query logging in any proxy as well; OAuth callbacks contain short-lived authorization codes.
5. Open Pi Life at the registered HTTPS origin, unlock if needed, then choose **Settings → WHOOP → Connect WHOOP**. Approve access on WHOOP. When Pi Life opens after connection, it attempts a sync automatically. **Sync WHOOP** remains available to force an immediate refresh.

Settings offers connect/reconnect, sync and confirmed disconnect/revocation. Connected readings also appear in Overview and Workouts: latest available recovery, resting heart rate, HRV, sleep performance, cycle strain and WHOOP workout history, with timestamps. When an authenticated user opens Pi Life, it attempts one automatic sync; the server skips provider requests if the previous sync was less than five minutes ago. Navigation within the app does not start another sync. The manual button always requests a fresh sync. The integration fetches the last 32 days to cover a full calendar month; the visible workout list shows the latest 30 days. It follows bounded pagination, deduplicates provider IDs, rotates refresh credentials before expiry, and preserves the previous snapshot on failed/incomplete sync. If an automatic sync fails, the saved readings remain visible and the manual button is available. WHOOP workout minutes feed Overview Movement, its 7/14/30-day charts, and weekly/monthly goal progress. The Workouts tab shows recent WHOOP workouts above manual history. A manual workout that overlaps a WHOOP session by at least half the shorter duration is counted once. The Overview Calories burned card shows latest scored WHOOP cycle energy as an estimate; “On your plate” and Nutrition show food eaten. WHOOP does not supply food intake, water intake, or study time. No timer-based background sync, webhook, copying WHOOP records into manual tables, or WHOOP-aware AI chat is implemented yet. WHOOP data is not sent to OpenAI.

Credentials and the synchronized snapshot are stored in `DATA_DIR/whoop.sqlite3` (mode 0600), a separate version-1 SQLite store initialized only on connection. This does not migrate or change `assistant.sqlite3`. Keep the integration database private; it contains refresh credentials and health data. Include it in secure local backups using SQLite's backup API; the existing deployment backup tooling has not been changed. A file lock serializes token rotation across workers. A short-lived, single-use OAuth state and secure HttpOnly browser cookie protect the callback; all other endpoints inherit the app access token and same-origin write guards. The callback returns no tokens. Disconnect requires confirmation and provider revocation before local deletion; if WHOOP is unavailable, retry later.
