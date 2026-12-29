import pytest
from fastapi.testclient import TestClient

from app.main import app, get_conn, get_investigator


@pytest.fixture
def client(world):
    conn, _ = world
    report = {"verdict": "쪼개기", "reason": "이유", "evidence": [1], "propose_block": True}
    app.dependency_overrides = {get_conn: lambda: conn, get_investigator: lambda: lambda c, i: {"report": report, "steps": []}}
    yield TestClient(app), conn
    app.dependency_overrides = {}


def status(conn, account_id):
    return conn.execute("SELECT status FROM accounts WHERE id = %s", (account_id,)).fetchone()["status"]


def test_block_needs_approval(client):
    http, conn = client
    approval = http.post("/alerts/1/investigate").json()["approval_id"]
    account = conn.execute("SELECT account_id FROM alerts WHERE id = 1").fetchone()["account_id"]
    assert status(conn, account) == "정상"
    assert http.post(f"/approvals/{approval}", json={"decision": "승인"}).status_code == 200
    assert status(conn, account) == "지급정지"
    assert http.post(f"/approvals/{approval}", json={"decision": "거절"}).status_code == 409


def test_reject_keeps_account_open(client):
    http, conn = client
    approval = http.post("/alerts/2/investigate").json()["approval_id"]
    account = http.post(f"/approvals/{approval}", json={"decision": "거절"}).json()["account_id"]
    assert status(conn, account) == "정상"


def test_bad_requests(client):
    http, _ = client
    assert http.post("/alerts/999/investigate").status_code == 404
    assert http.post("/approvals/1", json={"decision": "아무거나"}).status_code == 422
