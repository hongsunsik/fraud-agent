import pytest

import pixeltable_pgserver as pgserver
import psycopg
from psycopg.rows import dict_row

from app.seed import seed


def fake_embed(texts):
    """글자 수로 만든 가짜 임베딩. 테스트에서는 LLM 서버가 없어도 된다."""
    return [[float(len(t) % 7 + 1)] + [1.0] * 1023 for t in texts]


@pytest.fixture(scope="session")
def db_url(tmp_path_factory):
    server = pgserver.get_server(tmp_path_factory.mktemp("pg"))
    yield server.get_uri()
    server.cleanup()


@pytest.fixture
def world(db_url, monkeypatch):
    """새로 채운 DB와 정답 목록."""
    monkeypatch.setattr("app.llm.embed", fake_embed)
    with psycopg.connect(db_url, autocommit=True, row_factory=dict_row) as conn:
        yield conn, seed(conn, embed=fake_embed)


def alert_of(answers, scene):
    return next(a["alert_id"] for a in answers if a["scene"] == scene)
