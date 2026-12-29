"""시험지 전부를 조사시켜 정답률을 잰다. 실행: python -m eval.run [알림 번호 ...]"""
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from app import config, db
from app.agent import investigate
from app.tools import SUSPICIOUS


def run_case(case):
    with db.connect() as conn:
        out = investigate(conn, case["alert_id"])
    if out["stopped"] == "LLM 연결 실패":
        raise RuntimeError("LLM 서버에 연결하지 못했습니다. 정답률을 잴 수 없습니다")
    got = out["report"]["verdict"] if out["report"] else "못 끝냄"
    return case | {"got": got, "ok": got == case["answer"], **out}


def main():
    cases = json.loads((config.ROOT / "eval/cases.json").read_text(encoding="utf-8"))
    if sys.argv[1:]:
        cases = [c for c in cases if str(c["alert_id"]) in sys.argv[1:]]
    results, groups = [], defaultdict(list)
    # 네 건씩 같이 조사한다. Ollama를 OLLAMA_NUM_PARALLEL=4로 켜야 실제로 같이 돈다
    with ThreadPoolExecutor(4) as pool:
        for r in pool.map(run_case, cases):
            groups[r["answer"]].append(r["ok"])
            results.append(r)
            print(f"{'O' if r['ok'] else 'X'} {r['alert_id']:>2}번 정답 {r['answer']} / 답 {r['got']} ({r['scene']})", flush=True)
    print("\n종류별")
    for name, oks in groups.items():
        print(f"  {name}: {sum(oks)}/{len(oks)}")
    fraud = [r for r in results if r["answer"] in SUSPICIOUS]
    unsure = [r for r in results if r["answer"] == "담당자 확인"]
    normal = [r for r in results if r["answer"] == "정상"]
    print(f"전체 {sum(r['ok'] for r in results)}/{len(results)}")
    print(f"이상거래를 정상으로 놓침 {sum(r['got'] == '정상' for r in fraud)}/{len(fraud)}")
    print(f"정상을 이상거래로 잘못 잡음 {sum(r['got'] in SUSPICIOUS for r in normal)}/{len(normal)}")
    print(f"애매한데 넘기지 않고 정함 {sum(not r['ok'] for r in unsure)}/{len(unsure)}")
    print(f"분명한데 담당자에게 넘김 {sum(r['got'] == '담당자 확인' for r in fraud + normal)}/{len(fraud + normal)}")
    folder = config.ROOT / "eval/results"
    folder.mkdir(exist_ok=True)
    path = folder / f"{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({"version": config.version(), "results": results}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("기록:", path.relative_to(config.ROOT))


if __name__ == "__main__":
    main()
