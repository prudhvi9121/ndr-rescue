import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError

from app.db import get_snapshot, save_snapshot
from app.sync import public_fields, read_queue

EVENT = {
    "ndr_id": "N1", "awb": "A1", "brand": "Demo", "reason_code": "ADDRESS_ISSUE",
    "attempt_no": 1, "attempted_at": "2026-12-21T05:00:00Z", "payment_mode": "COD",
    "customer": {"name": "Private", "phone": "Private", "preferred_language": "ta"},
    "address": {"line1": "Private"}, "courier_remark": "Private",
}


def test_minimal_data():
    row = public_fields(EVENT)
    assert row["language"] == "ta"
    assert "Private" not in str(row)
    assert public_fields({**EVENT, "customer": {}})["language"] is None


def test_retries_and_pagination():
    replies = [
        httpx.Response(500), httpx.Response(429, headers={"Retry-After": "6"}),
        httpx.Response(200, json={"data": [EVENT], "next_page": 2, "total": 2}),
        httpx.Response(200, json={"data": [{**EVENT, "ndr_id": "N2"}], "next_page": None, "total": 2}),
    ]
    pages, waits = [], []

    def handler(request):
        pages.append(request.url.params["page"])
        return replies.pop(0)

    with httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)) as client:
        assert len(read_queue(client, waits.append)) == 2
    assert pages == ["1", "1", "1", "2"]
    assert 6 in waits and waits.count(2.1) == 4


def test_incomplete_import_rejected():
    def handler(request):
        return httpx.Response(200, json={"data": [], "total": 1, "next_page": None})

    with httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            read_queue(client, lambda _: None)


def test_failed_replacement_preserves_snapshot():
    database = create_engine("sqlite://")
    row = public_fields(EVENT)
    save_snapshot([row], database)
    before = get_snapshot(database)
    with pytest.raises(IntegrityError):
        save_snapshot([row, row], database)
    assert get_snapshot(database) == before
    save_snapshot([], database)
    assert get_snapshot(database)["cases"] == []
