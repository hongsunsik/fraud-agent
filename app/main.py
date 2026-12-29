"""서버. 조사시키기, 보고서 보기, 지급정지 승인하기."""
from typing import Literal

import requests
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel
import json

from app import config, db
from app.agent import investigate

app = FastAPI(title="이상거래 조사 에이전트")


def get_conn():
    with db.connect() as conn:
        yield conn


def get_investigator():
    return investigate


class Decision(BaseModel):
    decision: Literal["승인", "거절"]


@app.get("/")
def page():
    return FileResponse(config.ROOT / "app/static/index.html")


@app.get("/alerts")
def alerts(conn=Depends(get_conn)):
    return conn.execute("""
        SELECT a.id, a.account_id, a.reason, t.at, t.amount, c.status AS account_status,
               (SELECT report->>'verdict' FROM investigations i WHERE i.alert_id = a.id ORDER BY i.id DESC LIMIT 1) AS verdict
        FROM alerts a JOIN transactions t ON t.id = a.txn_id JOIN accounts c ON c.id = a.account_id
        ORDER BY a.id""").fetchall()


@app.post("/alerts/{alert_id}/investigate")
def run(alert_id: int, conn=Depends(get_conn), investigator=Depends(get_investigator)):
    alert = conn.execute("SELECT account_id FROM alerts WHERE id = %s", (alert_id,)).fetchone()
    if alert is None:
        raise HTTPException(404, "없는 알림입니다")
    try:
        out = investigator(conn, alert_id)
    except requests.exceptions.RequestException:
        raise HTTPException(503, "LLM 서버에 연결하지 못했습니다")
    steps = json.loads(json.dumps(out["steps"], ensure_ascii=False, default=str))
    report, approval_id = out["report"], None
    with conn.transaction():
        inv = conn.execute("INSERT INTO investigations (alert_id, report, steps) VALUES (%s, %s, %s) RETURNING id",
                           (alert_id, Jsonb(report) if report else None, Jsonb(steps))).fetchone()["id"]
        if report and report["propose_block"]:
            approval_id = conn.execute("INSERT INTO approvals (investigation_id, account_id) VALUES (%s, %s) RETURNING id",
                                       (inv, alert["account_id"])).fetchone()["id"]
    return {"investigation_id": inv, "report": report, "steps": steps, "approval_id": approval_id}


@app.post("/approvals/{approval_id}")
def decide(approval_id: int, body: Decision, conn=Depends(get_conn)):
    with conn.transaction():
        # '대기'일 때만 바꾼다. 두 사람이 동시에 눌러도 한 번만 처리된다
        row = conn.execute("""UPDATE approvals SET status = %s, decided_at = now()
                              WHERE id = %s AND status = '대기' RETURNING account_id""",
                           (body.decision, approval_id)).fetchone()
        if row is None:
            raise HTTPException(409, "없거나 이미 처리한 제안입니다")
        if body.decision == "승인":
            conn.execute("UPDATE accounts SET status = '지급정지' WHERE id = %s", (row["account_id"],))
    return {"approval_id": approval_id, "status": body.decision, "account_id": row["account_id"]}
