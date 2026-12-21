# NDR Rescue

A local, read-only dashboard for Dellivery's failed deliveries. Phase 1 covers importing open non-delivery reports (NDRs) and inspecting them. See [architecture](ARCHITECTURE.md) and [discovery](docs/discovery.md).

## Start on the prepared machine

Open this repository in your editor. Open two PowerShell terminals in its root. These instructions use Python, uv, Node.js 24 and npm. No cloud database, model key or login is required.

**1. Start the API in terminal A.** Leave it running. The API reads the local database.

```powershell
Set-Location backend
uv run --frozen uvicorn app.main:app --reload
```

Open [health](http://127.0.0.1:8000/api/health) and look for `{"status":"ok"}`. Explore the routes at [FastAPI docs](http://127.0.0.1:8000/docs).

**2. Start React in terminal B.** Leave this running too.

```powershell
Set-Location frontend
npm.cmd run dev
```

**3. Try the [dashboard](http://127.0.0.1:5173/).** Pick Unreachable. Click a tracking number (AWB). Check the attempt and language. Close the dialog, search for a brand and clear filters. The totals above the table describe the entire snapshot. The heading above the rows counts matches.

Stop each server with Ctrl+C. If the ports are occupied, check whether the app is already running.

## Get a fresh snapshot

From the repository root in a separate terminal, run the following once. Allow a few minutes for 40 pages and retries. Use one importer at a time per key.

```powershell
Set-Location backend
uv run --frozen python -m app.sync
```

After the success message, click **Reload snapshot**. That button reads the local database. Only the sync command calls the sandbox. A failed sync leaves the last successful snapshot in place. Check the key for a 401 error and wait before trying another sync after a 429.

## First install on a fresh clone only

From the root, install dependencies. The lockfiles reproduce the versions.

```powershell
Set-Location frontend
npm.cmd ci
Set-Location ../backend
uv sync --frozen
```

A clone has no credentials. If you already have a key, copy `.env.example` to `.env` in backend and set TMS_API_KEY there. Otherwise, the following PowerShell block creates a new test tenant in the [organizers' sandbox](https://d2fx6o52qv8n2b.cloudfront.net/) and saves its key locally. Skip this block on a configured machine.

```powershell
if (!(Test-Path .env)) {
    $tenant = Invoke-RestMethod -Method Post -Uri 'https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants' -ContentType 'application/json' -Body '{"name":"ndr-rescue-local"}'
    if (!$tenant.api_key) { throw 'Missing sandbox key' }
    "TMS_API_KEY=$($tenant.api_key)" | Set-Content .env -Encoding ascii
}
uv run --frozen python -m app.sync
```

Return to the repository root and follow steps 1–3. Keep the API on loopback. Never publish .env, queue.sqlite or the raw pilot pack. There are no test logins yet.

## Checks

From the root, run offline tests and a frontend build.

```powershell
Set-Location backend
uv run --frozen pytest -q
Set-Location ../frontend
npm.cmd run build
```

## Status and AI usage

- Working locally — paginated reads, retries, request pacing, sanitized local storage, failure filters, shipment or brand search, details and dashboard pagination.
- Planned — customer chat, agent, automated polling, reminders, write-backs, takeover, metrics, evaluation endpoints, authentication and deployment.
- Codex assisted with interpreting the pilot pack, designing the system, implementing the Phase 1 code and docs, and checking the sandbox, dashboard and tests. No runtime AI model is connected. Review each file and keep this log current before submission.
