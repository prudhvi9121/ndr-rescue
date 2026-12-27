"""Run one read-only import with python -m app.sync."""
import os
import time

import httpx

from .db import engine, metadata, save_snapshot
from .tms import TMS, wait_for_request


def public_fields(event):
    # Never copy the raw customer, courier notes, or address to the queue.
    return {
        "ndr_id": event["ndr_id"],
        "awb": event["awb"],
        "brand": event["brand"],
        "reason": event["reason_code"],
        "attempt": event["attempt_no"],
        "attempted_at": event["attempted_at"],
        "payment": event["payment_mode"],
        "language": (event.get("customer") or {}).get("preferred_language"),
    }


def fetch_page(client, page, sleep=time.sleep, pace=None):
    for attempt in range(5):
        # One sequential importer per sandbox key. Pace retries as well as reads.
        if pace:
            pace()
        else:
            sleep(2.1)
        try:
            response = client.get("/v1/ndr", params={"page": page, "status": "open", "per_page": 50})
        except httpx.TransportError:
            if attempt == 4:
                raise
            sleep(2 ** attempt)
            continue
        if response.status_code == 429 or response.is_server_error:
            if attempt == 4:
                response.raise_for_status()
            retry_after = response.headers.get("Retry-After", "")
            sleep(max(2 ** attempt, int(retry_after) if retry_after.isdigit() else 0))
            continue
        response.raise_for_status()
        return response.json()


def read_queue(client, sleep=time.sleep, pace=None):
    rows = {}
    page = 1
    seen = set()
    while page is not None:
        if page in seen:
            raise ValueError("The TMS repeated a page.")
        seen.add(page)
        body = fetch_page(client, page, sleep, pace)
        for event in body["data"]:
            rows[event["ndr_id"]] = public_fields(event)
        print(f"Page {page} | {len(rows)} open cases", flush=True)
        page = body["next_page"]
    if len(rows) != body["total"]:
        raise ValueError("The open queue changed during import. Run the sync again.")
    return list(rows.values())


def main():
    key = os.getenv("TMS_API_KEY")
    if not key:
        raise SystemExit("Set TMS_API_KEY in backend/.env before syncing.")
    try:
        metadata.create_all(engine)
        with httpx.Client(base_url=TMS, headers={"Authorization": f"Bearer {key}"}, timeout=15) as client:
            rows = read_queue(client, pace=wait_for_request)
        save_snapshot(rows)
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
        status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else type(error).__name__
        raise SystemExit(f"Sync failed ({status}). Previous snapshot preserved. Check the key and retry.") from None
    print(f"Saved {len(rows)} cases. Reload the dashboard to see them.")


if __name__ == "__main__":
    main()
