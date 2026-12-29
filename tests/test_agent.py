import pytest

from app.agent import investigate


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def script(*replies):
    """정해 둔 답을 차례로 하는 가짜 LLM."""
    left = list(replies)
    return lambda messages, specs: left.pop(0) if len(left) > 1 else left[0]


def alert_txn(conn, alert_id=1):
    return conn.execute("SELECT txn_id FROM alerts WHERE id = %s", (alert_id,)).fetchone()["txn_id"]


CHECKS = [call("get_alert", alert_id=1), call("compare_with_usual", alert_id=1),
          call("trace_money", alert_id=1), call("check_criteria", alert_id=1), call("search_rules", query="기준")]


def test_cannot_skip_checks(world):
    conn, _ = world
    out = investigate(conn, 1, script(call("get_alert", alert_id=1),
                                      call("submit_report", verdict="정상", reason="이유", evidence=[alert_txn(conn)])), max_steps=3)
    assert out["report"] is None and "먼저 확인" in out["steps"][1]["result"]


def test_finishes_with_report(world):
    conn, _ = world
    out = investigate(conn, 1, script(*CHECKS,
                                      call("submit_report", verdict="쪼개기", reason="이유", evidence=[alert_txn(conn)])))
    assert out["report"]["verdict"] == "쪼개기" and out["report"]["propose_block"] is True


@pytest.mark.parametrize("verdict", ["정상", "담당자 확인"])
def test_only_suspicious_proposes_block(world, verdict):
    conn, _ = world
    out = investigate(conn, 1, script(*CHECKS,
                                      call("submit_report", verdict=verdict, reason="이유", evidence=[alert_txn(conn)])))
    assert out["report"]["propose_block"] is False


def test_rejects_evidence_it_never_looked_up(world):
    conn, _ = world
    out = investigate(conn, 1, script(*CHECKS, call("submit_report", verdict="쪼개기", reason="이유", evidence=[999999])), max_steps=7)
    assert out["report"] is None and "조회한 적 없는" in out["steps"][-1]["result"]


def test_same_call_is_not_run_twice(world):
    out = investigate(world[0], 1, script(call("get_alert", alert_id=1)), max_steps=4)
    assert out["report"] is None
    assert [str(s["result"]).startswith("에러") for s in out["steps"]] == [False, True, True, True]


def test_tool_error_does_not_stop_the_agent(world):
    out = investigate(world[0], 1, script(call("없는_도구"), call("get_alert", alert_id=999), call("get_alert", wrong=1)), max_steps=3)
    assert all(s["result"].startswith("에러") for s in out["steps"])
