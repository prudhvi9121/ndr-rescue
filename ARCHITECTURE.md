# How a failed delivery moves through the system

## Working today

```mermaid
flowchart LR
  T[Sandbox TMS] -->|50 open reports per page| I[Python importer]
  I -->|Selected fields only| D[(SQLite snapshot)]
  D --> F[FastAPI]
  F -->|GET /api/cases| R[React operations dashboard]
```

The TMS holds the official shipment record. An AWB identifies the parcel. An NDR ID identifies a failed attempt. A parcel can have several attempts. The dashboard uses NDR IDs as row keys and AWBs for staff searches.

1. [sync.py](backend/app/sync.py) asks for each page until next_page is null. Each attempt waits 2.1 seconds. It retries temporary outages with increasing delays and respects numeric Retry-After values. The limit assumes a single importer for the key.
2. [db.py](backend/app/db.py) updates both tables in one transaction. **open_cases** stores ndr_id, awb, brand, reason, attempt, attempted_at, payment and language. **snapshot** holds one UTC update time. No raw customer record or free-text courier note is retained.
3. [main.py](backend/app/main.py) returns the saved queue. The key stays on the backend. The Vite development server forwards /api calls to FastAPI.
4. [main.jsx](frontend/src/main.jsx) renders ten rows at a time, converts times to IST and applies filters locally. A missing language stays unknown.

A full local snapshot is simple for 2,000 cases and avoids a sandbox call per click. A manual refresh can become stale. A changing feed can also shift between pages. The importer rejects a count mismatch, but equal counts cannot prove a consistent snapshot. For rollout, use recurring reconciliation, server-side filters and PostgreSQL with migrations. Keep durable history separate from this replaceable cache.

## Planned customer workflow

```mermaid
flowchart TD
  Feed[Webhook + periodic polling] --> Case[Find or create case]
  Case --> Chat[Customer chat]
  Chat --> Rules[Backend checks STOP and ownership]
  Rules -->|Eligible reply| Parse[Extract private fields locally and mask text]
  Parse --> AI[Interpret intent and language]
  AI --> Check[Validate action and required fields]
  Check -->|Missing or ambiguous| Chat
  Check -->|Ask for explicit confirmation| Chat
  Check -->|Valid and confirmed| Write[Save action and stable idempotency key]
  Write --> TMS[Update TMS and reconcile result]
  TMS --> Log[Record timeline and reply]
  Log --> Ops[Ops console and human takeover]
  Ops --> Rules
```

**Example.** On Monday a customer says “kal shaam”. The agent proposes Tuesday evening. The backend uses the current IST date, checks the allowed window and Sunday rule, then asks the customer to confirm the exact date. A changed answer invalidates the previous confirmation. On confirmation the backend persists one action before sending it. A lost response triggers a retry with the same Idempotency-Key. Report success only after verification.

### Next data model

| Record | Purpose |
|---|---|
| Shipment and NDR | Scope by sandbox tenant, then AWB and NDR ID. Keep old attempts. |
| Conversation | Link to NDR. Track language, pending proposal, human owner, state and reminder time. |
| Message and timeline | Store protected messages separately from redacted audit events with time and actor. |
| Action | Unique action ID, confirmed proposal version, stable key, attempts, status and result. |
| Opt-out | Suppress further messages immediately, cancel reminders and sync opt-out to TMS. |

Both the chat and test hooks should call the same handler. Enable the two required POST routes with an environment flag only after implementation.

- `/api/eval/conversations` accepts awb and tms_api_key. Read the requested tenant directly. Return conversation_id and messages containing text.
- `/api/eval/conversations/{id}/messages` accepts text. Finish any write-back before returning messages containing text.

Use one rate limiter per key across reads and writes. Disable request-body logging, keep credentials out of URLs and isolate evaluation tenants from the operations queue. Protect the console before public deployment.
