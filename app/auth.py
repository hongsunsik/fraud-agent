"""로그인. 담당자 만들기: python -m app.auth 이름"""
import getpass
import hashlib
import hmac
import secrets
import sys

from app import db

HOURS = 8  # 로그인이 유지되는 시간


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def set_user(conn, name, password):
    """담당자를 만든다. 이미 있으면 비밀번호를 바꾸고 전에 한 로그인을 끊는다."""
    if len(password) < 8:
        raise ValueError("비밀번호는 8자 이상이어야 합니다")
    salt = secrets.token_bytes(16)
    conn.execute("INSERT INTO users VALUES (%s, %s, %s) ON CONFLICT (name) DO UPDATE "
                 "SET salt = excluded.salt, password_hash = excluded.password_hash", (name, salt, hash_password(password, salt)))
    conn.execute("DELETE FROM sessions WHERE user_name = %s", (name,))


def login(conn, name, password):
    """맞으면 토큰을, 틀리면 None을 돌려준다. DB에는 토큰의 해시만 저장한다."""
    user = conn.execute("SELECT salt, password_hash FROM users WHERE name = %s", (name,)).fetchone()
    # 없는 이름이어도 똑같이 계산한다. 걸린 시간으로 이름이 있는지 알아낼 수 없게 한다
    got = hash_password(password, user["salt"] if user else b"0" * 16)
    if user is None or not hmac.compare_digest(got, user["password_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM sessions WHERE expires_at < now()")
    conn.execute("INSERT INTO sessions VALUES (%s, %s, now() + make_interval(hours => %s))", (hash_token(token), name, HOURS))
    return token


def who(conn, token):
    """토큰의 주인 이름. 없거나 시간이 지났으면 None."""
    row = conn.execute("SELECT user_name FROM sessions WHERE token_hash = %s AND expires_at > now()",
                       (hash_token(token or ""),)).fetchone()
    return row["user_name"] if row else None


def logout(conn, token):
    conn.execute("DELETE FROM sessions WHERE token_hash = %s", (hash_token(token or ""),))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("쓰는 법: python -m app.auth 이름")
    with db.connect() as conn:
        conn.execute(db.USERS)
        try:
            set_user(conn, sys.argv[1], getpass.getpass("비밀번호(8자 이상): "))
        except ValueError as err:
            sys.exit(str(err))
    print(f"{sys.argv[1]} 담당자를 저장했습니다")
