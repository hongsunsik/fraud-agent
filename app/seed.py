"""연습용 데이터를 만든다. 실제 고객 정보는 없다. 실행: python -m app.seed [번호]. 번호가 다르면 다른 거래가 나온다

정답은 DB에 넣지 않고 eval/cases.json에만 적는다. 에이전트가 정답을 볼 수 없게 하려는 것이다.
"""
import json
import random
import sys
from datetime import datetime, timedelta

from app import config, db, llm

DAY0 = datetime(2026, 9, 1)
ALERT_DAY = datetime(2026, 11, 16)


class Account:
    def __init__(self, number, rng, new=False):
        self.id, self.rng, self.rows = f"A{number:03d}", rng, []
        self.phone = f"기기-{rng.randrange(1000, 9999)}"
        self.friends = [f"상대-{rng.randrange(10000, 99999)}" for _ in range(6)]
        self.day = ALERT_DAY + timedelta(days=rng.randrange(0, 10))
        self.opened = self.day - timedelta(days=rng.randrange(8, 25)) if new else DAY0 - timedelta(days=rng.randrange(400, 3000))
        if not new:
            self.live_normally()

    def add(self, at, direction, amount, who, device=None):
        self.rows.append((at, direction, int(amount), who, device if direction == "출금" else None))
        return len(self.rows) - 1

    def out(self, at, amount, who, device=None):
        return self.add(at, "출금", amount, who, device or self.phone)

    def live_normally(self):
        """알림 나흘 전까지 두 달 반 동안의 평소 거래."""
        day, end = DAY0, self.day - timedelta(days=4)
        while day < end:
            if day.day == 25:
                self.add(day.replace(hour=9), "입금", 3_200_000, "회사")
            if self.rng.random() < 0.5:
                at = day.replace(hour=self.rng.randrange(9, 23), minute=self.rng.randrange(60))
                self.out(at, self.rng.randrange(5, 200) * 1000, self.rng.choice(self.friends))
            day += timedelta(days=1)

    def at(self, hour, minute=0, days=0):
        return self.day.replace(hour=hour, minute=minute) + timedelta(days=days)


def takeover(a):
    thief, who = f"기기-{a.rng.randrange(1000, 9999)}", f"상대-{a.rng.randrange(10000, 99999)}"
    hour, minute = a.rng.randrange(1, 5), a.rng.randrange(0, 20)
    for i in range(a.rng.randrange(2, 4)):
        last = a.out(a.at(hour, minute + i * 6), a.rng.randrange(30, 80) * 100_000, who, thief)
    return last, "평소보다 큰 출금"


def split(a):
    a.add(a.at(10), "입금", 60_000_000, f"상대-{a.rng.randrange(10000, 99999)}")
    for i in range(a.rng.randrange(4, 7)):
        last = a.out(a.at(11 + i, a.rng.randrange(60)), a.rng.randrange(910, 995) * 10_000, f"상대-{a.rng.randrange(10000, 99999)}")
    return last, "하루 출금 합계가 큼"


def mule(a):
    for i in range(a.rng.randrange(4, 7)):
        came, amount = a.at(9 + i * 2, a.rng.randrange(30)), a.rng.randrange(8, 30) * 100_000
        a.add(came, "입금", amount, f"상대-{a.rng.randrange(10000, 99999)}")
        last = a.out(came + timedelta(minutes=a.rng.randrange(3, 15)), amount * 0.98, f"상대-{a.rng.randrange(10000, 99999)}")
    return last, "새 계좌의 잦은 입출금"


def house(a):
    a.out(a.at(14, days=-30), 3_000_000, "집주인")
    return a.out(a.at(11), 30_000_000, "집주인"), "평소보다 큰 출금"


def new_phone(a):
    return a.out(a.at(15), 50_000, a.friends[0], f"기기-{a.rng.randrange(1000, 9999)}"), "처음 보는 기기"


def club(a):
    for i in range(7):
        a.add(a.at(12 + i, a.rng.randrange(60), days=-3), "입금", 50_000, f"회원-{i + 1}")
    return a.out(a.at(20), 340_000, "식당"), "여러 사람의 입금 뒤 출금"


def night(a):
    return a.out(a.at(1, 30), 28_000, a.friends[1]), "밤 시간 출금"


def repair(a):
    for days in (-21, -10):
        a.out(a.at(13, days=days), 9_500_000, "인테리어업체")
    return a.out(a.at(13), 9_500_000, "인테리어업체"), "1000만 원 바로 아래 출금"


# 아래 셋은 애매한 거래다. 정답은 "담당자 확인"

def known_at_night(a):
    return a.out(a.at(2, a.rng.randrange(60)), a.rng.randrange(40, 90) * 100_000, a.friends[0],
                 f"기기-{a.rng.randrange(1000, 9999)}"), "평소보다 큰 출금"


def two_near(a):
    a.add(a.at(10), "입금", 20_000_000, f"상대-{a.rng.randrange(10000, 99999)}")
    for hour in (11, 15):
        last = a.out(a.at(hour, a.rng.randrange(60)), a.rng.randrange(910, 995) * 10_000, f"상대-{a.rng.randrange(10000, 99999)}")
    return last, "하루 출금 합계가 큼"


def slow_mule(a):
    for i in range(a.rng.randrange(4, 7)):
        came, amount = a.at(9 + i * 2, a.rng.randrange(30)), a.rng.randrange(8, 30) * 100_000
        a.add(came, "입금", amount, f"상대-{a.rng.randrange(10000, 99999)}")
        last = a.out(came + timedelta(minutes=a.rng.randrange(45, 58)), amount * 0.98, f"상대-{a.rng.randrange(10000, 99999)}")
    return last, "새 계좌의 잦은 입출금"


PLAN = ([(takeover, "계정 탈취")] * 4 + [(split, "쪼개기")] * 4 + [(mule, "거쳐 가는 계좌")] * 4
        + [(house, "정상"), (house, "정상"), (new_phone, "정상"), (new_phone, "정상"),
           (club, "정상"), (club, "정상"), (night, "정상"), (repair, "정상")]
        + [(scene, "담당자 확인") for scene in (known_at_night, two_near, slow_mule) for _ in range(4)])


def build(seed=7):
    """[(계좌, 알림 거래 자리, 알림 이유, 정답, 상황 이름)]"""
    rng = random.Random(seed)
    plan = PLAN[:]
    rng.shuffle(plan)
    cases = []
    for number, (scene, answer) in enumerate(plan, 1):
        account = Account(number, rng, new=scene in (mule, slow_mule))
        index, reason = scene(account)
        cases.append((account, index, reason, answer, scene.__name__))
    return cases


def rule_chunks():
    chunks = []
    for part in (config.ROOT / "docs/rules.md").read_text(encoding="utf-8").split("# ")[1:]:
        title, text = part.split("\n", 1)
        chunks.append((title.strip(), text.strip()))
    return chunks


def seed(conn, embed=llm.embed, number=7):
    conn.execute(db.SCHEMA)
    answers = []
    for alert_id, (a, index, reason, answer, scene) in enumerate(build(number), 1):
        conn.execute("INSERT INTO accounts (id, opened_on) VALUES (%s, %s)", (a.id, a.opened.date()))
        ids = {}
        for i in sorted(range(len(a.rows)), key=lambda i: a.rows[i][0]):
            ids[i] = conn.execute(
                "INSERT INTO transactions (account_id, at, direction, amount, counterparty, device) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id", (a.id, *a.rows[i])).fetchone()["id"]
        conn.execute("INSERT INTO alerts VALUES (%s, %s, %s, %s)", (alert_id, a.id, ids[index], reason))
        answers.append({"alert_id": alert_id, "answer": answer, "scene": scene})
    chunks = rule_chunks()
    for i, ((title, text), vector) in enumerate(zip(chunks, embed([f"{t}: {x}" for t, x in chunks]))):
        conn.execute("INSERT INTO rules VALUES (%s, %s, %s, %s)", (i, title, text, str(vector)))
    return answers


if __name__ == "__main__":
    with db.connect() as conn:
        answers = seed(conn, number=int(sys.argv[1]) if sys.argv[1:] else 7)
        (config.ROOT / "eval/cases.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
        for table in ("accounts", "transactions", "alerts", "rules"):
            print(table, conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"])
