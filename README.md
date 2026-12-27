# NDR Rescue

NDR Rescue helps an operations desk resolve failed deliveries. Each non-delivery report (NDR) starts a conversation about a particular delivery attempt. The agent asks what the customer wants, checks the proposed change, and verifies the transport management system (TMS) record before reporting success.

[Discovery and pilot measures](docs/discovery.md) · [Architecture, data model and trade-offs](ARCHITECTURE.md) · [Evaluation API](#evaluation-api)

## Test access

Open the live link supplied separately to the panel. Select **Agent** for the queue, chat, takeover and shipment timelines. **Supervisor** adds analytics. **Admin** also manages staff. Use **Switch role** between checks. The hosted sandbox uses role buttons without a password. Anyone with the link can act as an administrator, so use synthetic data only. A local install starts with private staff sign-in.

1. In **Deliveries**, filter for a customer who was unreachable or requested a later delivery. Open the tracking number (AWB) and inspect the timeline.
2. Start a chat for an eligible open report. Request an available date and slot, such as “tomorrow evening” when tomorrow is a delivery day. The service uses India time and excludes Sundays. Check the proposal before confirming. Confirmation changes the sandbox.
3. Refresh the timeline and look for one scheduled attempt. A booking alone does not count as a rescued delivery.
4. Review saved transcripts in **Conversations**. On a separate active case, try human takeover. As Supervisor, open analytics and select **Check TMS** to refresh delivery evidence.

## Feature status

| Area | Implementation and limits |
| --- | --- |
| TMS integration | Paginated import, paced requests, bounded retries, idempotency keys and read-back. The queue is a snapshot. Refresh the import to reconcile closed cases. |
| Conversation agent | English, Hinglish, Hindi and Tamil. Handles rescheduling, address and landmark correction with pincode checks, COD-to-prepaid requests and confirmed return to origin. Address correction and booking require separate confirmations. The TMS handles payment links and settlement. |
| Follow-up | Web chat supports automatic first contact, one reminder and escalation. New automatic outreach is paused on the hosted sandbox. Set `AUTO_OUTREACH=1` before startup to monitor new failures in your own tenant. There is no outbound voice or SMS service. |
| Operations | Queue filters, historical conversations, staff takeover, per-shipment timelines, contacted and resolved counts, rescue percentage, resolution time and cost estimates. A rescue requires delivery evidence after a recovery action. |
| Safeguards | STOP suppresses further messaging. Refusals and abuse follow bounded response rules. The agent cannot authorize discounts or refunds. Only allowlisted words can reach the optional local model. Address drafts are encrypted. |
| Evaluation | Both grading routes are enabled on the submitted deployment. The offline harness covers 300 examples. Brand-specific configuration and voice calls are outside this pilot. |

## Run locally

Use Python 3.11 or newer, uv, Node.js 24 and npm. Run these PowerShell commands from the repository root. Use a dedicated synthetic tenant from the [organizer's TMS sandbox](https://d2fx6o52qv8n2b.cloudfront.net/). Never commit a key, an address encryption key, a database or the supplied pilot pack.

### 1. Install and configure

```powershell
Set-Location backend
uv sync --frozen
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `TMS_API_KEY` in the local `backend/.env` using your sandbox key. To create a fresh tenant instead, run the following once from `backend` with a blank key in the copied file. The command keeps the key out of terminal output.

```powershell
if ((Get-Content .env) -ccontains 'TMS_API_KEY=') {
    $tenant = Invoke-RestMethod -Method Post -Uri 'https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants' -ContentType 'application/json' -Body '{"name":"ndr-rescue-local"}'
    if (!$tenant.api_key) { throw 'Missing TMS key' }
    $lines = Get-Content .env | ForEach-Object { if ($_ -ceq 'TMS_API_KEY=') { "TMS_API_KEY=$($tenant.api_key)" } else { $_ } }
    $lines | Set-Content .env -Encoding ascii
    Remove-Variable tenant, lines
}
```

See [backend/.env.example](backend/.env.example) for all options. Keep `SANDBOX_ROLE_PICKER=0` for private access. The optional Ollama integration handles indirect time phrases. Set `OLLAMA_MODEL=` to disable it. Local SQLite storage and the address draft key are created as needed.

### 2. Start the backend

From `backend`, run the first two commands on initial setup. The importer reads live pages with rate limiting and may take several minutes. Choose your own password at the prompts.

```powershell
uv run --frozen python -m app.sync
uv run --frozen python -m app.accounts create admin --role admin
uv run --frozen python -m uvicorn app.main:app --no-access-log
```

Check [API health](http://127.0.0.1:8000/api/health). Leave this terminal running.

### 3. Start the dashboard

In a second terminal at the repository root, run the following.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [the dashboard](http://127.0.0.1:5173/) and sign in with your local account. Use **Staff** to create other roles.

## Evaluation API

Set `EVAL_ENABLED=1` and restart the backend to register both routes locally. The grader sends JSON without a staff login. Use the key belonging to the requested shipment. Each response message has only a `text` field.

| POST path | Request | Successful response shape |
| --- | --- | --- |
| `/api/eval/conversations` | `{"awb":"<awb>","tms_api_key":"<key>"}` | `{"conversation_id":"<id>","messages":[{"text":"..."}]}` |
| `/api/eval/conversations/{id}/messages` | `{"text":"Tomorrow evening"}` | `{"messages":[{"text":"..."}]}` |

Keep the returned ID private. A silent turn returns `{"messages":[]}`. After an ambiguous write, retry the same turn with the same ID to allow reconciliation. Sessions are in memory, expire after two idle hours or a restart, and stay separate from dashboard analytics. Disable access and body logging.

## Tests and pilot replay

From the repository root, run the offline checks. The replay command requires the organizer's original JSONL file outside this repository. Replace the example path.

```powershell
Set-Location backend
uv run --frozen python -m pytest -q
uv run --frozen python -m app.evaluate "C:\pilot\sample_conversations.jsonl" --report ../pilot-results.json
Set-Location ../frontend
node --test tests/session.test.mjs
npm.cmd run build
```

All 300 supplied examples passed the offline replay with simulated TMS responses and a fixed reference date. This measures agreement on the provided examples. On 27 December 2026, four live sandbox rescheduling conversations on Railway, one per supported language, each produced exactly one scheduled event after repeated confirmation. Lost responses were tested in simulation.

## Deployment

The [Dockerfile](Dockerfile) builds the React frontend and serves it with FastAPI in one Railway service. Use one worker and one replica, generate the HTTPS domain and mount a persistent volume at `/data`. Provide `TMS_API_KEY` and a stable, privately generated Fernet `ADDRESS_KEY` through service variables. Keep both outside the image. The entry point imports the first snapshot and serves `/api/health` for monitoring. Reuse the same volume and encryption key on redeployment.

Set `EVAL_ENABLED=1` for grading. Only set `SANDBOX_ROLE_PICKER=1` for a disposable sandbox where every visitor may have full admin privileges. The image defaults to paused outreach, private sign-in, disabled evaluation and no local model. For a private deployment, provision staff using the account command inside the running service.

## AI usage log

| Stage | Assistance and checks |
| --- | --- |
| Discovery and design | OpenAI Codex helped interpret the pilot brief, define metrics and plan the workflow. Scope and assumptions are documented in the discovery note. |
| Implementation | Codex assisted with FastAPI, React, TMS integration, agent rules, approved multilingual replies, access controls and the evaluation harness. The optional local model proposes a slot. Server code validates and writes each action. |
| Verification and delivery | Codex assisted with automated tests, pilot replay, live sandbox checks, Railway deployment, documentation and repository preparation. The hosted pilot uses deterministic rules with the local model disabled. |
