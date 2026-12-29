"""서버. 조사시키기, 보고서 보기, 지급정지 승인하기."""
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel
import json

from app import auth, config, db, privacy
from app.agent import investigate

app = FastAPI(title="이상거래 조사 에이전트")


def get_conn():
    with db.connect() as conn:
        yield conn


def get_user(conn=Depends(get_conn), session: str | None = Cookie(None)):
    """로그인한 담당자 이름. 로그인하지 않았으면 여기서 멈춘다."""
    name = auth.who(conn, session)
    if name is None:
        raise HTTPException(401, "로그인해야 합니다")
    return name


def get_investigator():
    return investigate


def check_switch(conn, name):
    """차단 스위치가 꺼져 있으면 여기서 멈춘다. 끄기: python -m app.switch 지급정지 끄기"""
    if not conn.execute("SELECT is_on FROM switches WHERE name = %s", (name,)).fetchone()["is_on"]:
        raise HTTPException(503, f"{name} 기능을 꺼 두었습니다")


def propose_block(conn, investigation_id, account_id):
    """지급정지 제안 번호를 돌려준다. 이미 기다리는 제안이 있으면 새로 만들지 않고 그 번호를 준다."""
    if conn.execute("SELECT status FROM accounts WHERE id = %s", (account_id,)).fetchone()["status"] == "지급정지":
        return None
    conn.execute("INSERT INTO approvals (investigation_id, account_id) VALUES (%s, %s) "
                 "ON CONFLICT (account_id) WHERE status = '대기' DO NOTHING", (investigation_id, account_id))
    return conn.execute("SELECT id FROM approvals WHERE account_id = %s AND status = '대기'", (account_id,)).fetchone()["id"]


class Login(BaseModel):
    name: str
    password: str


class Decision(BaseModel):
    decision: Literal["승인", "거절"]


@app.get("/")
def page():
    return FileResponse(config.ROOT / "app/static/index.html")


@app.post("/login")
def login(body: Login, response: Response, conn=Depends(get_conn)):
    token = auth.login(conn, body.name, body.password)
    if token is None:
        raise HTTPException(401, "이름이나 비밀번호가 다릅니다")
    # httponly: 화면의 자바스크립트가 못 읽는다. strict: 다른 사이트에서 보낸 요청에는 안 붙는다
    response.set_cookie("session", token, httponly=True, samesite="strict", max_age=auth.HOURS * 3600)
    return {"name": body.name}


@app.post("/logout")
def logout(response: Response, conn=Depends(get_conn), session: str | None = Cookie(None)):
    auth.logout(conn, session)
    response.delete_cookie("session")
    return {}


@app.get("/alerts")
def alerts(conn=Depends(get_conn), user=Depends(get_user)):
    return conn.execute("""
        SELECT a.id, a.account_id, a.reason, t.at, t.amount, c.status AS account_status,
               (SELECT report->>'verdict' FROM investigations i WHERE i.alert_id = a.id ORDER BY i.id DESC LIMIT 1) AS verdict
        FROM alerts a JOIN transactions t ON t.id = a.txn_id JOIN accounts c ON c.id = a.account_id
        ORDER BY a.id""").fetchall()


@app.post("/alerts/{alert_id}/investigate")
def run(alert_id: int, conn=Depends(get_conn), user=Depends(get_user), investigator=Depends(get_investigator)):
    check_switch(conn, "조사")
    alert = conn.execute("SELECT account_id FROM alerts WHERE id = %s", (alert_id,)).fetchone()
    if alert is None:
        raise HTTPException(404, "없는 알림입니다")
    out = investigator(conn, alert_id)
    steps = json.loads(json.dumps(out["steps"], ensure_ascii=False, default=str))
    report, approval_id = out["report"], None
    private = privacy.find_private(steps, {})  # 화면에는 그대로 보여 주고, 저장할 때만 가린다
    saved = privacy.mask({"report": report, "steps": steps, "messages": out["messages"]}, private)
    with conn.transaction():
        inv = conn.execute("""INSERT INTO investigations (alert_id, report, steps, messages, version, tokens, stopped, started_by)
                              VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                           (alert_id, Jsonb(saved["report"]) if report else None, Jsonb(saved["steps"]), Jsonb(saved["messages"]),
                            Jsonb(config.version()), out["tokens"], out["stopped"], user)).fetchone()["id"]
        if report and report["propose_block"]:
            approval_id = propose_block(conn, inv, alert["account_id"])
    if out["stopped"] == "LLM 연결 실패":
        raise HTTPException(503, f"LLM 서버에 연결하지 못했습니다 (조사 기록 {inv}번)")
    return {"investigation_id": inv, "report": report, "stopped": out["stopped"], "steps": steps, "approval_id": approval_id}


@app.post("/approvals/{approval_id}")
def decide(approval_id: int, body: Decision, conn=Depends(get_conn), user=Depends(get_user)):
    if body.decision == "승인":
        check_switch(conn, "지급정지")
    with conn.transaction():
        # '대기'일 때만 바꾼다. 두 사람이 동시에 눌러도 한 번만 처리된다
        row = conn.execute("""UPDATE approvals SET status = %s, decided_at = now(), decided_by = %s
                              WHERE id = %s AND status = '대기' RETURNING account_id""",
                           (body.decision, user, approval_id)).fetchone()
        if row is None:
            raise HTTPException(409, "없거나 이미 처리한 제안입니다")
        if body.decision == "승인":
            conn.execute("UPDATE accounts SET status = '지급정지' WHERE id = %s", (row["account_id"],))
    return {"approval_id": approval_id, "status": body.decision, "account_id": row["account_id"]}
