import pytest
from fastapi.testclient import TestClient

from app import auth, privacy
from app.main import app, get_conn, get_investigator
from app.switch import set_switch


OUT = {"report": None, "stopped": None, "steps": [], "messages": [], "tokens": 10}


@pytest.fixture
def client(world):
    conn, _ = world
    report = {"verdict": "쪼개기", "reason": "이유", "evidence": [1], "propose_block": True}
    app.dependency_overrides = {get_conn: lambda: conn, get_investigator: lambda: lambda c, i: OUT | {"report": report}}
    auth.set_user(conn, "담당자1", "password-1")
    http = TestClient(app)
    assert http.post("/login", json={"name": "담당자1", "password": "password-1"}).status_code == 200
    yield http, conn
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


def test_investigating_twice_makes_one_proposal(client):
    http, conn = client
    first, second = (http.post("/alerts/1/investigate").json()["approval_id"] for _ in range(2))
    assert first == second
    http.post(f"/approvals/{first}", json={"decision": "승인"})
    assert http.post("/alerts/1/investigate").json()["approval_id"] is None  # 이미 막은 계좌


def test_switch_stops_only_that_feature(client):
    http, conn = client
    approval = http.post("/alerts/1/investigate").json()["approval_id"]
    set_switch(conn, "지급정지", False)
    assert http.post(f"/approvals/{approval}", json={"decision": "승인"}).status_code == 503
    assert http.post("/alerts/2/investigate").status_code == 200
    set_switch(conn, "조사", False)
    assert http.post("/alerts/2/investigate").status_code == 503


def test_failed_investigation_is_saved(client):
    http, conn = client
    app.dependency_overrides[get_investigator] = lambda: lambda c, i: OUT | {"stopped": "LLM 연결 실패"}
    assert http.post("/alerts/1/investigate").status_code == 503
    row = conn.execute("SELECT stopped, version, tokens FROM investigations").fetchone()
    assert row["stopped"] == "LLM 연결 실패" and row["version"]["model"] and row["tokens"] == 10


@pytest.mark.parametrize("method, path", [("GET", "/alerts"), ("POST", "/alerts/1/investigate"), ("POST", "/approvals/1")])
def test_needs_login(client, method, path):
    http, _ = client
    http.cookies.clear()
    assert http.request(method, path, json={"decision": "승인"}).status_code == 401


def test_login_logout_and_expiry(client):
    http, conn = client
    for name, password in (("담당자1", "틀린-비밀번호"), ("없는사람", "password-1")):
        assert http.post("/login", json={"name": name, "password": password}).status_code == 401
    token = http.cookies["session"]
    assert conn.execute("SELECT 1 FROM sessions WHERE token_hash = %s", (token,)).fetchone() is None  # 토큰 그대로는 저장하지 않는다
    http.post("/logout")
    assert auth.who(conn, token) is None  # 쿠키를 복사해 뒀어도 못 쓴다
    token = auth.login(conn, "담당자1", "password-1")
    conn.execute("UPDATE sessions SET expires_at = now() - interval '1 minute'")
    assert auth.who(conn, token) is None


def test_records_who_did_it(client):
    http, conn = client
    approval = http.post("/alerts/1/investigate").json()["approval_id"]
    http.post(f"/approvals/{approval}", json={"decision": "거절"})
    row = conn.execute("SELECT i.started_by, a.decided_by FROM approvals a JOIN investigations i ON i.id = a.investigation_id").fetchone()
    assert row == {"started_by": "담당자1", "decided_by": "담당자1"}


def test_saved_record_is_masked(client):
    http, conn = client
    row = {"account_id": "A001", "counterparty": "상대-12345", "device": "기기-9876", "amount": 5000}
    out = OUT | {"report": {"verdict": "정상", "reason": "상대-12345에게 보냄", "evidence": [1], "propose_block": False},
                 "steps": [{"tool": "get_alert", "result": row}], "messages": [{"role": "tool", "content": str(row)}]}
    app.dependency_overrides[get_investigator] = lambda: lambda c, i: out
    assert "상대-12345" in http.post("/alerts/1/investigate").text  # 담당자 화면에는 그대로 보인다
    saved = str(conn.execute("SELECT report, steps, messages FROM investigations").fetchone())
    assert not any(v in saved for v in ("A001", "상대-12345", "기기-9876")) and "상대#1에게 보냄" in saved and "5000" in saved


def test_old_details_are_cleared(client):
    http, conn = client
    app.dependency_overrides[get_investigator] = lambda: lambda c, i: OUT | {"messages": [{"role": "user", "content": "글"}]}
    for _ in range(2):
        http.post("/alerts/1/investigate")
    conn.execute("UPDATE investigations SET created_at = now() - interval '91 days' WHERE id = (SELECT min(id) FROM investigations)")
    assert privacy.clear_old(conn, 90) == 1
    assert [len(r["messages"]) for r in conn.execute("SELECT messages FROM investigations ORDER BY id")] == [0, 1]
