import pytest

from app import tools
from tests.conftest import alert_of


def test_takeover_looks_unusual(world):
    conn, answers = world
    r = tools.compare_with_usual(conn, alert_of(answers, "takeover"))
    assert r["처음_보는_기기"] and r["처음_보내는_상대"] and r["이번_시각"] < 6
    assert r["나타난_징후_개수"] == 4


def test_known_landlord_is_not_new(world):
    conn, answers = world
    r = tools.compare_with_usual(conn, alert_of(answers, "house"))
    assert not r["처음_보는_기기"] and not r["처음_보내는_상대"]


def test_trace_is_in_time_order(world):
    conn, answers = world
    rows = tools.trace_money(conn, alert_of(answers, "mule"), 24)["거래"]
    assert len(rows) >= 8 and [r["at"] for r in rows] == sorted(r["at"] for r in rows)


def test_counts_tell_scenes_apart(world):
    conn, answers = world
    count = lambda scene: tools.trace_money(conn, alert_of(answers, scene))["센_것"]
    quick, near = "입금_후_30분_안에_90퍼센트_이상_나간_횟수", "900만원_이상_1000만원_미만_출금_건수"
    assert count("mule")[quick] >= 4 and count("mule")[near] == 0
    assert count("split")[near] >= 4 and count("split")[quick] == 0
    assert count("repair")[near] == 1 and count("club")[quick] == 0


def test_missing_alert(world):
    with pytest.raises(ValueError):
        tools.get_alert(world[0], 999)


def test_answers_are_not_in_db(world):
    conn, _ = world
    columns = conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'alerts'").fetchall()
    assert {c["column_name"] for c in columns} == {"id", "account_id", "txn_id", "reason"}


def test_criteria_match_the_scene(world):
    conn, answers = world
    want = {"takeover": ("계정 탈취", "넘음"), "split": ("쪼개기", "넘음"), "mule": ("거쳐 가는 계좌", "넘음"),
            "known_at_night": ("계정 탈취", "애매함"), "two_near": ("쪼개기", "애매함"), "slow_mule": ("거쳐 가는 계좌", "애매함")}
    for a in answers:
        got = [(k, v["결과"]) for k, v in tools.check_criteria(conn, a["alert_id"]).items() if v["결과"] != "안 넘음"]
        assert got == ([want[a["scene"]]] if a["scene"] in want else []), a
