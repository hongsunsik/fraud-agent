"""조사 기록에서 개인정보를 가리고, 오래된 기록을 지운다. 실행: python -m app.privacy"""
from app import config, db

LABELS = {"account_id": "계좌", "counterparty": "상대", "device": "기기"}


def find_private(data, found):
    """도구 결과에서 가릴 값을 찾아 {진짜 값: 가린 이름}으로 모은다. 같은 값은 같은 이름이 된다."""
    if isinstance(data, dict):
        for key, value in data.items():
            if key in LABELS and value and value not in found:
                number = sum(name.startswith(LABELS[key]) for name in found.values()) + 1
                found[value] = f"{LABELS[key]}#{number}"
            find_private(value, found)
    elif isinstance(data, list):
        for value in data:
            find_private(value, found)
    return found


def mask(data, found):
    """글자 안에 들어 있는 진짜 값까지 모두 가린 이름으로 바꾼다."""
    if isinstance(data, dict):
        return {key: mask(value, found) for key, value in data.items()}
    if isinstance(data, list):
        return [mask(value, found) for value in data]
    if isinstance(data, str):
        for value in sorted(found, key=len, reverse=True):  # 긴 것부터 바꿔야 일부만 바뀌지 않는다
            data = data.replace(value, found[value])
    return data


def clear_old(conn, days):
    """오래된 조사의 자세한 기록을 지운다. 판단과 승인 기록은 남긴다."""
    return conn.execute("UPDATE investigations SET steps = '[]', messages = '[]' "
                        "WHERE created_at < now() - make_interval(days => %s) AND messages <> '[]'", (days,)).rowcount


if __name__ == "__main__":
    with db.connect() as conn:
        print(f"{config.RECORD_DAYS}일 지난 기록 {clear_old(conn, config.RECORD_DAYS)}건을 지웠습니다")
