# How a failed delivery moves through the system

## System diagram

```mermaid
flowchart LR
  T[Sandbox TMS] -->|50 open reports per page| I[Python importer]
  T -->|Rotating page checks| P[FastAPI feed monitor]
  P -->|Detected reports and deadlines| D
  P -->|Check live eligibility and start chat| C
  I -->|Selected fields only| D[(SQLite snapshot)]
  D --> F[FastAPI]
  R[React operations dashboard] -->|Staff login| A[FastAPI staff access]
  A <-->|Accounts and session digests| D
  A -->|Staff only| F
  F -->|GET /api/cases| R
  F -->|Saved conversation index and read-only transcripts| R
  R -->|AWB lookup| H[Shipment timeline]
  D -->|Reports, activity and cached events| H
  T -->|Read-only shipment refresh| H
  T -->|Read counts and shipment timelines| K[Analytics refresh]
  K -->|Approved events and timestamps| D
  F -->|Analytics for supervisors and admins| R
  E[External evaluator] -->|Sandbox key then conversation ID| V[In-memory evaluation sessions]
  V -->|Shared business rules| C
  R -->|Chat messages| C[FastAPI conversation handler]
  C <-->|Masked history and revisions| D
  W[FastAPI follow-up worker] <-->|Due times and chat revisions| D
  W -->|Check shipment and report| T
  R -->|Takeover and desk replies| C
  C <-->|Indirect time phrases only| M[Local Ollama]
  C -->|Coverage, confirmed deliveries, payment changes, returns, STOP| T
  T -->|Read back shipment| C
```

[auth.py](backend/app/auth.py) checks server-side sessions and roles through FastAPI dependencies in [main.py](backend/app/main.py). The React dashboard requests the current profile before loading case data. Local workers run independently of interactive sessions. The health probe and the separate, opt-in evaluation protocol do not require staff cookies.

## Data model and trade-offs

The TMS holds the official shipment record. An AWB identifies the parcel. An NDR ID identifies a failed attempt. A parcel can have several attempts. The dashboard uses NDR IDs as row keys and AWBs for staff searches.

1. [sync.py](backend/app/sync.py) asks for each page until next_page is null. The importer and chat client share the **tms_pace** table to space requests by 2.1 seconds for a single configured sandbox tenant. They retry temporary failures.
2. [db.py](backend/app/db.py) replaces two tables in one transaction. **open_cases** stores ndr_id, awb, brand, reason, attempt, attempted_at, payment and language. **snapshot** holds one UTC update time. **conversations** stores the shipment ID, revision and conversation state including masked messages, date, slot and any current action key. The importer leaves this table alone.
3. [main.py](backend/app/main.py) returns the saved queue. The key stays on the backend. The Vite development server forwards /api calls to FastAPI.
4. [main.jsx](frontend/src/main.jsx) renders ten rows at a time, converts times to IST and applies filters locally. A missing language stays unknown.

The queue is a local snapshot so filtering 2,000 reports needs no per-click TMS request. When the TMS verifies a scheduled reattempt or return, the same transaction saves the chat and removes that report ID from the open queue. The history, chat and timeline remain searchable under **Conversations → Archived**. Changing an address alone leaves the attempt open.

With `AUTO_OUTREACH=1`, the poller also reconciles changes made outside the dashboard. It keeps only sanitized rows from the latest visit to each open page. It discards incomplete sweeps when the reported total or local snapshot version changes. A full set of pages with the expected sizes and unique report count replaces the snapshot atomically. The dashboard checks the snapshot version every five seconds. A changed total, malformed page or failed request can delay reconciliation. An external change that swaps two IDs without changing the count may take another sweep to appear. The sandbox provides no point-in-time cursor. The shared TMS pacer covers both polling and user actions.

## Operations metrics

Analytics uses **report_history** for stable cohorts across imports and **shipment_checks** for the latest verified timeline per tracked shipment. **tms_totals** stores a separate tenant-wide open and closed count. A user-triggered refresh reads TMS through the shared rate limiter. Filtering and chart refreshes use local data. Delivery outcomes require evidence beyond the booking and RTO decision events. Cost inputs stay in the browser.

## Automatic first contact

[Intake](backend/app/intake.py) polls the sandbox without requiring a public webhook. It saves page progress in **ndr_feed**, and records detection, deadline, retry and first-contact times in **outreach**. New rows are added to **open_cases**. The dispatcher rechecks the exact report and shipment, then uses the same opening templates as manual chat. A conditional update and the conversation primary key protect against duplicate greetings. First contact means a message persisted to the local web chat.

## Refused deliveries

Return to Origin can start during any active automated conversation. STOP takes priority. Recognized abuse closes the chat with one polite reply and a masked transcript entry. A clear parcel refusal discards the current proposal and any unverified address draft. Keeping the parcel reopens the unfinished task. A separate confirmation creates the return action. Before writing, the backend verifies the shipment and matches the original open report by AWB, ID and failure reason. A retry checks for an existing confirmed return first. The dashboard shows **RTO registered** once the shipment status and timeline both show `RTO_CONFIRMED` and no delivery is booked.

## Payment mode

COD conversion checks the live amount, asks for explicit approval and saves the pending key before the TMS write. The TMS owns the payment link. A read-back of `PREPAID_PENDING` means the customer still needs to pay. The status check reads the TMS without sending a new payment request. The chat never processes payment or infers settlement.

## No reply and desk takeover

Follow-up starts with a new chat. FastAPI runs an asynchronous worker that checks SQLite for due conversations every two seconds between batches. It reads the live shipment and report outside the transaction. A conditional update checks the revision and local opt-out before publishing a reminder or escalating. The second deadline starts when the reminder is actually recorded. The first reply removes the deadline. After escalation, only an operator can reply. The dashboard polls local chat state independently of the TMS snapshot.

## Customer workflow and remaining design

Address correction uses local parsing, encrypted temporary drafts, explicit confirmation and read-back of all four fields. Verification moves the same chat into delivery scheduling with no proposed date or slot. The address key stays separate from the new booking key. The dashboard shows **Awaiting slot** until the agent has a complete proposal. A fresh confirmation authorizes the reattempt. The diagram below includes future webhooks and individual assignment.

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

### Conversation history and rescue rate

[archive.py](backend/app/archive.py) starts with the saved conversations and joins report history and current queue membership by NDR ID. This preserves each attempt for the same AWB after a full import. The paginated index excludes message bodies. The transcript reads saved messages and activity timestamps without restoring encrypted drafts or invoking a write path. Staff can explicitly switch to active chat for eligible in-queue reports.

The rescue percentage uses unique contacted AWBs in the selected cohort. Pending shipments remain in the denominator. A booking, address update or completed payment must precede delivery during that attempt to count as a rescue. The rate is undefined for an empty cohort.

### Shipment timeline

Shipment history joins **report_history** by AWB to **shipment_activity** by NDR ID. Each committed chat turn records its sender, event type, time and message index without copying message text. Staff actions include the authenticated username. A sanitized **shipment_checks** snapshot per AWB supports both analytics and timeline views. A refresh replaces the snapshot after validation. Historical turns without timestamps remain undated.

### Proposed changes for a larger rollout

| Record | Purpose |
|---|---|
| Shipment and NDR | Scope by sandbox tenant, then AWB and NDR ID. Keep old attempts. |
| Conversation | Link to NDR. Track language, pending proposal, human owner, state and reminder time. |
| Messages | Move protected messages out of chat state while preserving links to existing activity events. |
| Action | Unique action ID, confirmed proposal version, stable key, attempts, status and result. |
| Opt-out | Suppress further messages immediately, cancel reminders and sync opt-out to TMS. |

### Evaluation API

Evaluation sessions use the same opening, customer-turn, write verification and completion logic as the dashboard. Set `EVAL_ENABLED=1` before starting the API to register two POST routes.

- `POST /api/eval/conversations` accepts `awb` and `tms_api_key`. Read the requested tenant directly. Return exactly `conversation_id` and `messages`.
- `POST /api/eval/conversations/{id}/messages` accepts `text`. Finish any write-back before returning only `messages` with the new replies in order. Return `{"messages":[]}` for silence. Both endpoints use a single `text` field per message.

The configured tenant shares the operations rate limiter. Other credentials use separate pacing buckets. The evaluation worker keeps sessions in memory and expires them after two idle hours. Each session uses the supplied sandbox credential. Its conversations never enter the operations queue or analytics. Use one API worker. On Railway, enable the routes for grading with the service variable `EVAL_ENABLED=1`. Set it back to `0` and redeploy after grading. Disable access and body logging so conversation IDs and credentials stay out of logs.
