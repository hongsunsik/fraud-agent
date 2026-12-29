"""차단 스위치. 문제가 생기면 서버를 끄지 않고 기능 하나만 끈다.
실행: python -m app.switch 지급정지 끄기"""
import sys

from app import db


def set_switch(conn, name, is_on):
    if conn.execute("UPDATE switches SET is_on = %s WHERE name = %s RETURNING name", (is_on, name)).fetchone() is None:
        raise ValueError(f"{name} 스위치는 없습니다")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("켜기", "끄기"):
        sys.exit("쓰는 법: python -m app.switch [조사|지급정지] [켜기|끄기]")
    with db.connect() as conn:
        set_switch(conn, sys.argv[1], sys.argv[2] == "켜기")
    print(sys.argv[1], sys.argv[2])
