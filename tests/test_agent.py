import pytest
import requests

from app import config
from app.agent import check_verdict, investigate
from tests.conftest import alert_of


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def script(*replies):
    """정해 둔 답을 차례로 하는 가짜 LLM."""
    left = list(replies)
    return lambda messages, specs: left.pop(0) if len(left) > 1 else left[0]


def alert_txn(conn, alert_id=1):
    return conn.execute("SELECT txn_id FROM alerts WHERE id = %s", (alert_id,)).fetchone()["txn_id"]


def checks(n):
    return [call("get_alert", alert_id=n), call("compare_with_usual", alert_id=n),
            call("trace_money", alert_id=n), call("check_criteria", alert_id=n), call("search_rules", query="기준")]


def test_cannot_skip_checks(world):
    conn, _ = world
    out = investigate(conn, 1, script(call("get_alert", alert_id=1),
                                      call("submit_report", verdict="정상", reason="이유", evidence=[alert_txn(conn)])), max_steps=3)
    assert out["report"] is None and "먼저 확인" in out["steps"][1]["result"]


@pytest.mark.parametrize("scene, verdict, block", [
    ("split", "쪼개기", True), ("house", "정상", False), ("two_near", "담당자 확인", False)])
def test_only_suspicious_proposes_block(world, scene, verdict, block):
    conn, answers = world
    n = alert_of(answers, scene)
    out = investigate(conn, n, script(*checks(n), call("submit_report", verdict=verdict, reason="이유", evidence=[alert_txn(conn, n)])))
    assert out["report"]["verdict"] == verdict and out["report"]["propose_block"] is block


def test_rejects_evidence_it_never_looked_up(world):
    conn, _ = world
    out = investigate(conn, 1, script(*checks(1), call("submit_report", verdict="쪼개기", reason="이유", evidence=[999999])), max_steps=7)
    assert out["report"] is None and "조회한 적 없는" in out["steps"][-1]["result"]


def test_wrong_verdict_is_sent_back_and_can_be_fixed(world):
    conn, answers = world
    n = alert_of(answers, "takeover")
    report = lambda verdict: call("submit_report", verdict=verdict, reason="이유", evidence=[alert_txn(conn, n)])
    out = investigate(conn, n, script(*checks(n), report("담당자 확인"), report("계정 탈취")))
    assert "결과와 다릅니다" in out["steps"][-2]["result"] and out["report"]["verdict"] == "계정 탈취"


@pytest.mark.parametrize("result, good, bad", [
    ("넘음", ["쪼개기"], ["정상", "담당자 확인", "계정 탈취"]),
    ("애매함", ["담당자 확인"], ["정상", "쪼개기"]),
    ("안 넘음", ["정상", "담당자 확인"], ["쪼개기"])])
def test_verdict_must_match_criteria(result, good, bad):
    criteria = {"쪼개기": {"결과": result}, "계정 탈취": {"결과": "안 넘음"}}
    assert all(check_verdict(v, criteria) is None for v in good) and all(check_verdict(v, criteria) for v in bad)


def test_failed_check_does_not_count(world):
    conn, _ = world
    wrong = [*checks(1)[:3], call("check_criteria", alert_id=2), checks(1)[4]]
    out = investigate(conn, 1, script(*wrong, call("submit_report", verdict="정상", reason="이유", evidence=[alert_txn(conn)])), max_steps=6)
    assert "먼저 확인" in out["steps"][-1]["result"]


def test_same_call_is_not_run_twice(world):
    out = investigate(world[0], 1, script(call("get_alert", alert_id=1)), max_steps=4)
    assert out["report"] is None
    assert [str(s["result"]).startswith("에러") for s in out["steps"]] == [False, True, True, True]


def test_tool_error_does_not_stop_the_agent(world):
    out = investigate(world[0], 1, script(call("없는_도구"), call("get_alert", alert_id=999), call("get_alert", wrong=1)), max_steps=3)
    assert all(s["result"].startswith("에러") for s in out["steps"])


def test_cannot_look_at_other_alerts(world):
    out = investigate(world[0], 1, script(call("get_alert", alert_id=2), call("trace_money", alert_id=3)), max_steps=2)
    assert all("1번 알림만" in s["result"] for s in out["steps"])


def test_stops_at_token_limit(world, monkeypatch):
    monkeypatch.setattr(config, "MAX_TOKENS", 100)
    out = investigate(world[0], 1, script(call("get_alert", alert_id=1) | {"tokens": 60}))
    assert out["stopped"] == "토큰 한도 초과" and out["tokens"] == 120 and len(out["steps"]) == 2


def test_llm_failure_keeps_the_record(world):
    replies = iter([call("get_alert", alert_id=1)])

    def chat(messages, specs):
        try:
            return next(replies)
        except StopIteration:
            raise requests.exceptions.ConnectionError
    out = investigate(world[0], 1, chat)
    assert out["stopped"] == "LLM 연결 실패" and len(out["steps"]) == 1
