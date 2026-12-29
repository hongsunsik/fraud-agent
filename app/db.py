"""DB 연결과 표."""
import threading

import psycopg
from psycopg.rows import dict_row

from app import config

# 담당자와 로그인. app.seed를 다시 돌려도 지우지 않는다
USERS = """
CREATE TABLE IF NOT EXISTS users (
    name          text PRIMARY KEY,
    salt          bytea NOT NULL,
    password_hash bytea NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_name  text NOT NULL REFERENCES users,
    expires_at timestamptz NOT NULL
);
"""

SCHEMA = USERS + """
CREATE EXTENSION IF NOT EXISTS vector;
DROP TABLE IF EXISTS switches, approvals, investigations, alerts, transactions, accounts, rules;

CREATE TABLE accounts (
    id        text PRIMARY KEY,
    opened_on date NOT NULL,
    status    text NOT NULL DEFAULT '정상'
);
CREATE TABLE transactions (
    id           serial PRIMARY KEY,
    account_id   text NOT NULL REFERENCES accounts,
    at           timestamp NOT NULL,
    direction    text NOT NULL CHECK (direction IN ('입금', '출금')),
    amount       bigint NOT NULL CHECK (amount > 0),
    counterparty text NOT NULL,
    device       text
);
CREATE INDEX ON transactions (account_id, at);
CREATE TABLE alerts (
    id         integer PRIMARY KEY,
    account_id text NOT NULL REFERENCES accounts,
    txn_id     integer NOT NULL REFERENCES transactions,
    reason     text NOT NULL
);
CREATE TABLE rules (
    id        integer PRIMARY KEY,
    title     text NOT NULL,
    text      text NOT NULL,
    embedding vector(1024)
);
CREATE TABLE investigations (
    id         serial PRIMARY KEY,
    alert_id   integer NOT NULL REFERENCES alerts,
    report     jsonb,
    steps      jsonb NOT NULL,
    messages   jsonb NOT NULL,
    version    jsonb NOT NULL,
    tokens     integer NOT NULL,
    stopped    text,
    started_by text NOT NULL REFERENCES users,
    created_at timestamp NOT NULL DEFAULT now()
);
CREATE TABLE approvals (
    id               serial PRIMARY KEY,
    investigation_id integer NOT NULL REFERENCES investigations,
    account_id       text NOT NULL REFERENCES accounts,
    status           text NOT NULL DEFAULT '대기' CHECK (status IN ('대기', '승인', '거절')),
    decided_at       timestamp,
    decided_by       text REFERENCES users
);
-- 계좌 하나에 기다리는 제안은 하나만 있을 수 있다
CREATE UNIQUE INDEX one_waiting ON approvals (account_id) WHERE status = '대기';
CREATE TABLE switches (
    name text PRIMARY KEY,
    is_on boolean NOT NULL
);
INSERT INTO switches VALUES ('조사', true), ('지급정지', true);
"""

_local_url = None
_lock = threading.Lock()


def database_url():
    """DATABASE_URL이 없으면 pg_data 폴더에 PostgreSQL을 켠다 (개발용)."""
    global _local_url
    if config.DATABASE_URL:
        return config.DATABASE_URL
    with _lock:  # 요청 여러 개가 동시에 와도 한 번만 켠다
        if _local_url is None:
            import pixeltable_pgserver as pgserver
            _local_url = pgserver.get_server(config.ROOT / "pg_data").get_uri()
    return _local_url


def connect():
    return psycopg.connect(database_url(), autocommit=True, row_factory=dict_row)
