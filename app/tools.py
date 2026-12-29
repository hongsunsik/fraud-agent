"""에이전트가 쓰는 도구. 모두 읽기만 한다. 계좌를 바꾸는 도구는 없다."""
from statistics import median

from app import llm


def get_alert(conn, alert_id):
    """알림과, 알림이 울린 거래를 돌려준다."""
    row = conn.execute("""
        SELECT a.id AS alert_id, a.reason, a.account_id, c.opened_on,
               t.id AS txn_id, t.at, t.direction, t.amount, t.counterparty, t.device
        FROM alerts a JOIN transactions t ON t.id = a.txn_id JOIN accounts c ON c.id = a.account_id
        WHERE a.id = %s""", (alert_id,)).fetchone()
    if row is None:
        raise ValueError(f"{alert_id}번 알림은 없습니다")
    return row


def compare_with_usual(conn, alert_id):
    """알림 거래를 그 계좌의 평소 출금과 견준다. 사흘 안의 거래는 같은 사건일 수 있어 평소에서 뺀다."""
    alert = get_alert(conn, alert_id)
    usual = conn.execute("""
        SELECT at, amount, counterparty, device FROM transactions
        WHERE account_id = %s AND direction = '출금' AND at < %s - interval '3 days'
        """, (alert["account_id"], alert["at"])).fetchall()
    result = {
        "txn_id": alert["txn_id"], "이번_금액": alert["amount"], "이번_시각": alert["at"].hour,
        "계좌_만든_지_며칠": (alert["at"].date() - alert["opened_on"]).days,
        "평소_출금_건수": len(usual),
    }
    if usual:
        result |= {
            "평소_출금_중간값": int(median(u["amount"] for u in usual)),
            "평소_출금_최댓값": max(u["amount"] for u in usual),
            "처음_보는_기기": alert["device"] not in {u["device"] for u in usual},
            "처음_보내는_상대": alert["counterparty"] not in {u["counterparty"] for u in usual},
            "평소_밤_0시_6시_출금_건수": sum(u["at"].hour < 6 for u in usual),
        }
        signs = {
            "처음 보는 기기": result["처음_보는_기기"],
            "평소 쓰지 않는 밤 시간": alert["at"].hour < 6 and result["평소_밤_0시_6시_출금_건수"] == 0,
            "처음 보내는 상대": result["처음_보내는_상대"],
            "평소 최댓값보다 큰 금액": alert["amount"] > result["평소_출금_최댓값"],
        }
        found = [name for name, yes in signs.items() if yes]
        result |= {"나타난_징후": found, "나타난_징후_개수": len(found)}
    return result


def trace_money(conn, alert_id, hours=48):
    """알림 거래 앞뒤 시간 안의 돈 흐름과, 거기서 센 숫자를 돌려준다."""
    alert = get_alert(conn, alert_id)
    hours = max(1, min(int(hours), 24 * 30))
    rows = conn.execute("""
        SELECT id AS txn_id, at, direction, amount, counterparty FROM transactions
        WHERE account_id = %s AND at BETWEEN %s - make_interval(hours => %s) AND %s + make_interval(hours => %s)
        ORDER BY at LIMIT 40""", (alert["account_id"], alert["at"], hours, alert["at"], hours)).fetchall()
    return {"센_것": count_flow(rows), "거래": rows}


def count_flow(rows):
    """LLM이 자주 틀리는 세기와 빼기를 대신 한다. 판단은 하지 않는다."""
    ins = [r for r in rows if r["direction"] == "입금"]
    outs = [r for r in rows if r["direction"] == "출금"]
    quick = slow = 0  # 들어온 돈의 90% 이상이 한 번에 나간 횟수. 30분 안 / 30분 넘고 60분 안
    for i in ins:
        waits = [(o["at"] - i["at"]).total_seconds() / 60 for o in outs
                 if o["at"] >= i["at"] and i["amount"] * 0.9 <= o["amount"] <= i["amount"]]
        wait = min(waits, default=None)
        if wait is not None:
            quick += wait <= 30
            slow += 30 < wait <= 60
    return {
        "입금_건수": len(ins), "출금_건수": len(outs),
        "입금_후_30분_안에_90퍼센트_이상_나간_횟수": quick,
        "입금_후_30분_넘고_60분_안에_90퍼센트_이상_나간_횟수": slow,
        "900만원_이상_1000만원_미만_출금_건수": sum(9_000_000 <= o["amount"] < 10_000_000 for o in outs),
    }


def check_criteria(conn, alert_id):
    """docs/rules.md의 숫자 기준과 비교한다. 결과는 넘음, 애매함, 안 넘음 중 하나. 규정을 바꾸면 여기도 같이 바꾼다."""
    signs = compare_with_usual(conn, alert_id).get("나타난_징후", [])
    flow = trace_money(conn, alert_id, 48)["센_것"]
    near = flow["900만원_이상_1000만원_미만_출금_건수"]
    quick = flow["입금_후_30분_안에_90퍼센트_이상_나간_횟수"]
    slow = flow["입금_후_30분_넘고_60분_안에_90퍼센트_이상_나간_횟수"]
    known = "처음 보내는 상대" not in signs

    def grade(over, unsure):
        return "넘음" if over else "애매함" if unsure else "안 넘음"

    return {
        "계정 탈취": {"확인한_값": f"징후 {len(signs)}개 {signs}", "기준": "3개 이상. 전에 거래한 상대면 애매함",
                  "결과": grade(len(signs) >= 3 and not known, len(signs) >= 3)},
        "쪼개기": {"확인한_값": f"900만 원대 출금 {near}건", "기준": "이틀 안에 3건 이상. 2건이면 애매함",
                "결과": grade(near >= 3, near == 2)},
        "거쳐 가는 계좌": {"확인한_값": f"받고 거의 다 보낸 일이 30분 안에 {quick}번, 30분에서 60분 사이에 {slow}번",
                     "기준": "30분 안에 2번 이상. 60분 안에 2번 이상이면 애매함", "결과": grade(quick >= 2, quick + slow >= 2)},
    }


def search_rules(conn, query, top=4):
    """조사 규정에서 뜻이 가까운 글을 찾는다."""
    vector = str(llm.embed([query])[0])
    return conn.execute("SELECT title, text FROM rules ORDER BY embedding <=> %s::vector LIMIT %s",
                        (vector, top)).fetchall()


TOOLS = {f.__name__: f for f in (get_alert, compare_with_usual, trace_money, check_criteria, search_rules)}


def spec(name, description, properties, required):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required}}}


ALERT_ID = {"alert_id": {"type": "integer", "description": "알림 번호"}}
VERDICTS = ["계정 탈취", "쪼개기", "거쳐 가는 계좌", "정상", "담당자 확인"]
SUSPICIOUS = VERDICTS[:3]

SPECS = [
    spec("get_alert", "알림과 알림이 울린 거래를 본다. 맨 먼저 부른다", ALERT_ID, ["alert_id"]),
    spec("compare_with_usual", "알림 거래의 금액, 기기, 상대, 시각을 그 계좌의 평소 출금과 견준다", ALERT_ID, ["alert_id"]),
    spec("trace_money", "알림 거래 앞뒤로 들어오고 나간 돈과, 기준에 맞는 거래가 몇 건인지 센 것을 본다",
         ALERT_ID | {"hours": {"type": "integer", "description": "앞뒤로 몇 시간을 볼지. 기본 48"}}, ["alert_id"]),
    spec("check_criteria", "종류마다 규정의 숫자 기준과 비교한 결과(넘음, 애매함, 안 넘음)를 본다. 판단하기 전에 부른다", ALERT_ID, ["alert_id"]),
    spec("search_rules", "조사 규정을 찾는다. 판단하기 전에 부른다",
         {"query": {"type": "string", "description": "지금까지 확인한 사실을 한 문장으로. 예: 처음 보는 기기로 새벽에 큰 금액을 처음 보내는 상대에게 보냄"}}, ["query"]),
    spec("submit_report", "조사를 끝내고 보고서를 낸다. 다른 도구로 사실을 확인한 다음 마지막에 한 번 부른다", {
        "verdict": {"type": "string", "enum": VERDICTS, "description": "판단"},
        "reason": {"type": "string", "description": "판단한 이유. 확인한 숫자를 넣어 두세 문장"},
        "evidence": {"type": "array", "items": {"type": "integer"}, "description": "근거가 된 거래 번호(txn_id)"},
    }, ["verdict", "reason", "evidence"]),
]
