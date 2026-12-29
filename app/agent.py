"""에이전트 반복문. LLM이 도구를 고르고, 여기서 실행하고, 결과를 다시 보낸다."""
import json
import time

import requests

from app import config, llm
from app.tools import SPECS, SUSPICIOUS, TOOLS, VERDICTS

PROMPT = """너는 은행의 이상거래 조사 담당자다.
알림을 조사해서 계정 탈취, 쪼개기, 거쳐 가는 계좌, 정상, 담당자 확인 중 하나로 판단한다.
- 기준에 애매하게 걸치면 정하지 말고 담당자 확인으로 넘긴다.
- 알림이 울렸다고 이상거래인 것은 아니다. 정상인 경우도 많다.
- 도구로 확인한 사실만 쓴다. 추측하지 않는다.
- 규정을 읽고, check_criteria에서 넘음이나 애매함이 있는지 본 다음 판단한다. 숫자 비교를 직접 하지 않는다.
- 끝나면 submit_report를 부른다."""


def check_report(args, seen):
    """보고서가 잘못됐으면 이유를, 괜찮으면 None을 돌려준다."""
    if args.get("verdict") not in VERDICTS:
        return f"verdict는 {VERDICTS} 중 하나여야 합니다"
    if not str(args.get("reason", "")).strip():
        return "reason이 비어 있습니다"
    evidence = args.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        return "evidence에 거래 번호를 하나 이상 넣어야 합니다"
    unknown = [e for e in evidence if e not in seen]
    if unknown:
        return f"조회한 적 없는 거래 번호입니다: {unknown}"
    return None


def check_verdict(verdict, criteria):
    """판단이 check_criteria 결과와 어긋나면 이유를, 맞으면 None을 돌려준다."""
    over = [name for name, c in criteria.items() if c["결과"] == "넘음"]
    unsure = [name for name, c in criteria.items() if c["결과"] == "애매함"]
    if over:
        allowed = over
    elif unsure:
        allowed = ["담당자 확인"]
    else:
        allowed = ["정상", "담당자 확인"]  # 기준에 안 걸려도 사람에게 넘기는 것은 막지 않는다
    if verdict in allowed:
        return None
    return (f"check_criteria 결과와 다릅니다. 넘음: {over}, 애매함: {unsure}. "
            f"verdict는 {allowed} 중 하나여야 합니다. reason도 여기에 맞게 다시 쓰세요")


MUST_CHECK = {"compare_with_usual", "trace_money", "check_criteria", "search_rules"}


def txn_ids(result):
    """도구 결과 안에 나온 거래 번호를 모두 모은다."""
    if isinstance(result, dict):
        own = {result["txn_id"]} if "txn_id" in result else set()
        return own.union(*(txn_ids(v) for v in result.values()))
    if isinstance(result, list):
        return set().union(*(txn_ids(v) for v in result))
    return set()


def investigate(conn, alert_id, chat=llm.chat, max_steps=10):
    """알림 하나를 조사한다. report는 보고서(못 끝내면 None), stopped는 못 끝낸 이유,
    steps는 부른 도구 기록, messages는 LLM과 주고받은 글 전부, tokens는 쓴 토큰 수."""
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": f"{alert_id}번 알림을 조사해 줘."}]
    steps, seen, called = [], set(), set()
    tokens = 0

    def finish(report, stopped=None):
        return {"report": report, "stopped": stopped, "steps": steps, "messages": messages, "tokens": tokens}

    for _ in range(max_steps):
        if tokens >= config.MAX_TOKENS:
            return finish(None, "토큰 한도 초과")
        start = time.perf_counter()
        try:
            reply = dict(chat(messages, SPECS))
        except requests.exceptions.RequestException:
            return finish(None, "LLM 연결 실패")  # 여기까지 한 기록은 남긴다
        tokens += reply.pop("tokens", 0)
        seconds = round(time.perf_counter() - start, 2)
        messages.append(reply)

        if not reply.get("tool_calls"):
            messages.append({"role": "user", "content": "글로 답하지 말고 submit_report를 불러서 끝내라."})
            steps.append({"tool": None, "args": None, "result": reply.get("content", ""), "seconds": seconds})
            continue

        for tool_call in reply["tool_calls"]:
            name, args = tool_call["function"]["name"], tool_call["function"]["arguments"]
            key = name + json.dumps(args, sort_keys=True, ensure_ascii=False)

            if name == "submit_report":
                # 에러가 난 도구는 확인한 것으로 치지 않는다
                done = {s["tool"]: s["result"] for s in steps if not str(s["result"]).startswith("에러")}
                skipped = MUST_CHECK - done.keys()
                if skipped:
                    problem = f"먼저 확인해야 합니다: {sorted(skipped)}"
                else:
                    problem = check_report(args, seen) or check_verdict(args["verdict"], done["check_criteria"])
                steps.append({"tool": name, "args": args, "result": problem or "접수됨", "seconds": seconds})
                if problem is None:
                    report = {k: args[k] for k in ("verdict", "reason", "evidence")}
                    # 지급정지를 제안할지는 LLM이 아니라 규정대로 코드가 정한다
                    report["propose_block"] = report["verdict"] in SUSPICIOUS
                    return finish(report)
                result = f"에러: {problem}"
            elif str(args.get("alert_id", alert_id)) != str(alert_id):
                # LLM이 다른 알림 번호를 넣어도 다른 고객의 거래는 보여 주지 않는다
                result = f"에러: 지금은 {alert_id}번 알림만 볼 수 있습니다"
                steps.append({"tool": name, "args": args, "result": result, "seconds": seconds})
            elif key in called:
                result = "에러: 같은 도구를 같은 값으로 이미 불렀습니다. 앞의 결과를 쓰세요"
                steps.append({"tool": name, "args": args, "result": result, "seconds": seconds})
            else:
                called.add(key)
                result = run_tool(conn, name, args)
                seen |= txn_ids(result)
                steps.append({"tool": name, "args": args, "result": result, "seconds": seconds})

            messages.append({"role": "tool", "tool_name": name,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
    return finish(None, "반복 한도 초과")


def run_tool(conn, name, args):
    if name not in TOOLS:
        return f"에러: {name} 도구는 없습니다. 쓸 수 있는 도구: {list(TOOLS)}"
    try:
        return TOOLS[name](conn, **args)
    except Exception as err:  # 도구가 실패해도 LLM이 읽고 다시 고를 수 있게 글자로 돌려준다
        return f"에러: {type(err).__name__} {err}"
