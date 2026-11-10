# Validation — November 5, 2026

Completed locally on macOS with Python 3.11.18 and Node 22.22.2 (ARM64):

| Check | Result |
| --- | --- |
| Backend `pytest` | **25 passed** |
| Frontend `npm run typecheck` | **Passed** |
| Frontend `npm run build` | **Passed**, no oversized chunk warning after splitting chart/date bundles |
| Playwright desktop Chromium | **3 passed** |
| Playwright iPhone 13 viewport in Chromium | **3 passed** |
| Deployment shell syntax | **Passed** with `bash -n` |
| Local port 8011 preflight | **Passed** before app startup |
| Local Uvicorn startup on 8011 | **Passed** |

Backend coverage includes all five log types' CRUD, workout exercise replacement/cascade, UTC normalization, Chicago midnight and 23-/25-hour DST days, daily/weekly aggregation, goals, image MIME/content/size rejection, photo confirmation/deletion, malformed/refused/unavailable AI responses, database tool retrieval and privacy exclusions, invalid-tool grounding prevention, rate limits, cross-origin/body guards, optional authentication, and persistence across app restarts.

Browser tests use the actual production build and a temporary SQLite database on port 8012. They cover manual meal confirmation, persistence across reload, edit/delete, dashboard updates, workout exercises, study and hydration logging, missing-key error recovery, mocked photo analysis followed by real editable confirmation/photo storage, and goal updates. Desktop and mobile screenshots were inspected and overflow assertions passed. Test data is isolated from local app data.

One initial browser assertion searched for `500` as an entire text node, but the rendered hydration value correctly included its `ml` unit. The assertion was corrected to verify `500ml`; all six tests then passed. Node installations on this Mac have differing CPU architectures; final checks use the ARM64 Node 22 installation matching the downloaded frontend dependencies.

Remaining verification limits:

- **No live OpenAI calls:** no API key was configured. Provider interactions were mocked; live credentials, account model access, latency, and nutrition quality need checking after configuration.
- **No Pi deployment:** explicitly deferred by the user. Linux ARM64 installation, systemd startup/reboot, Tailscale HTTPS, and actual Pi memory/performance are not verified. Deployment files are prepared, not executed. Life Agent on port 8000 was not modified, restarted, or deployed over.
- **No physical iPhone/Safari test:** Chromium device emulation validates responsive layouts and interactions, not native camera/HEIC handling or Safari Add to Home Screen. PWA files are included; offline tracking is intentionally unsupported.
- The backend tests emit one upstream Starlette deprecation warning about its `httpx` test transport. All tests pass; this is not an application runtime error.

Reproduction commands and deployment instructions are in [README.md](README.md).
