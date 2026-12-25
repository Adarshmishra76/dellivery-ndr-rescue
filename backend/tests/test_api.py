import os
from uuid import uuid4
import pytest
from sqlalchemy import select
from app.models import Tenant


def test_health_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_health_ready_success_and_failure(client, monkeypatch):
    monkeypatch.setattr(client.app.state.redis, "ping", lambda: True)
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"] == {"database": True, "redis": True}
    monkeypatch.setattr(client.app.state.redis, "ping", lambda: False)
    assert client.get("/health/ready").status_code == 503


@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="requires dedicated Redis")
def test_live_redis_readiness(client):
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["redis"] is True


def test_ops_auth_and_tenant(client, headers):
    assert client.get("/api/ops/shipments").status_code == 401
    assert client.get("/api/ops/shipments", headers={**headers, "X-Ops-Key": "bad"}).status_code == 401
    assert client.get("/api/ops/shipments", headers={"X-Ops-Key": headers["X-Ops-Key"]}).status_code == 400
    assert client.get("/api/ops/shipments", headers={**headers, "X-Tenant": "missing"}).status_code == 404


def test_list_pagination_and_reason_filter(client, headers):
    r = client.get("/api/ops/shipments?per_page=2", headers=headers)
    assert r.status_code == 200
    page = r.json()
    assert len(page["data"]) == 2 and page["total"] == 5 and page["next_page"] == 2
    last = client.get("/api/ops/shipments?page=3&per_page=2", headers=headers).json()
    assert len(last["data"]) == 1 and last["next_page"] is None
    matched = client.get("/api/ops/shipments?reason=ADDRESS_ISSUE", headers=headers).json()
    assert matched["total"] == 1
    assert matched["data"][0]["awb"] == "DEMO-AWB-002"
    assert "customer_ciphertext" not in r.text and "customer_contact_hash" not in r.text
    assert r.headers["cache-control"] == "no-store"


def test_shipment_detail_and_timeline(client, headers):
    r = client.get("/api/ops/shipments/DEMO-AWB-001", headers=headers)
    assert r.status_code == 200
    assert r.json()["ndr_events"][0]["reason_code"] == "CUSTOMER_NOT_REACHABLE"
    assert "courier_remark_ciphertext" not in r.text
    assert client.get("/api/ops/shipments/missing", headers=headers).status_code == 404
    timeline = client.get("/api/ops/shipments/DEMO-AWB-001/timeline", headers=headers).json()
    assert timeline["total"] == 1
    assert timeline["data"][0]["event_type"] == "NDR_RECEIVED"


def test_conversation_detail(client, headers):
    page = client.get("/api/ops/conversations?owner=AGENT&state=NEW", headers=headers).json()
    assert page["total"] == 5
    id_ = page["data"][0]["id"]
    detail = client.get(f"/api/ops/conversations/{id_}", headers=headers).json()
    assert detail["messages"][0]["actor"] == "SYSTEM"
    assert detail["messages"][0]["text"] == "Synthetic demonstration; no message sent."
    assert "body_ciphertext" not in str(detail)


def test_tenant_filtered_reads(client, headers, migrated):
    with migrated() as db:
        db.add(Tenant(slug="other", name="Other test tenant"))
        db.commit()
    id_ = client.get("/api/ops/conversations", headers=headers).json()["data"][0]["id"]
    other_headers = {**headers, "X-Tenant": "other"}
    assert client.get("/api/ops/shipments", headers=other_headers).json()["total"] == 0
    assert client.get("/api/ops/shipments/DEMO-AWB-001", headers=other_headers).status_code == 404
    assert client.get(f"/api/ops/conversations/{id_}", headers=other_headers).status_code == 404


def test_invalid_inputs_not_echoed(client, headers):
    r = client.get("/api/ops/shipments?per_page=120", headers=headers)
    assert r.status_code == 422
    assert r.json() == {"detail": "Invalid request parameters"}
    r = client.get("/api/ops/conversations/not-a-uuid", headers=headers)
    assert r.status_code == 422 and "not-a-uuid" not in r.text


def test_summary_and_disabled_eval(client, headers):
    assert client.get("/api/ops/summary", headers=headers).json() == {
        "shipments": 5, "ndr_events": 5, "conversations": 5, "contacted": 0,
    }
    assert client.post("/api/eval/conversations", json={}).status_code == 404


def test_tms_manual_write_route_disabled(client,headers):
    cid=client.get("/api/ops/conversations",headers=headers).json()["data"][0]["id"]
    response=client.post(f"/api/ops/tms/conversations/{cid}/operations",headers=headers,
                         json={"action":"rto","confirmation_version":0,"confirmed":True,"payload":{"reason":"synthetic"}})
    assert response.status_code==404
