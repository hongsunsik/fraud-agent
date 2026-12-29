"""에이전트 반복문. LLM이 도구를 고르고, 여기서 실행하고, 결과를 다시 보낸다."""
import json
import time

from app import llm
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
    """알림 하나를 조사한다. {"report": 보고서 또는 None, "steps": 부른 도구 기록}을 돌려준다."""
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": f"{alert_id}번 알림을 조사해 줘."}]
    steps, seen, called = [], set(), set()

    for _ in range(max_steps):
        start = time.perf_counter()
        reply = chat(messages, SPECS)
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
                skipped = MUST_CHECK - {s["tool"] for s in steps}
                problem = f"먼저 확인해야 합니다: {sorted(skipped)}" if skipped else check_report(args, seen)
                steps.append({"tool": name, "args": args, "result": problem or "접수됨", "seconds": seconds})
                if problem is None:
                    report = {k: args[k] for k in ("verdict", "reason", "evidence")}
                    # 지급정지를 제안할지는 LLM이 아니라 규정대로 코드가 정한다
                    report["propose_block"] = report["verdict"] in SUSPICIOUS
                    return {"report": report, "steps": steps}
                result = f"에러: {problem}"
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
    return {"report": None, "steps": steps}


def run_tool(conn, name, args):
    if name not in TOOLS:
        return f"에러: {name} 도구는 없습니다. 쓸 수 있는 도구: {list(TOOLS)}"
    try:
        return TOOLS[name](conn, **args)
    except Exception as err:  # 도구가 실패해도 LLM이 읽고 다시 고를 수 있게 글자로 돌려준다
        return f"에러: {type(err).__name__} {err}"
