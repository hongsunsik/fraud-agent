import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# .env 파일이 있으면 읽는다. 이미 정해진 환경 변수는 덮지 않는다
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

DATABASE_URL = os.environ.get("DATABASE_URL", "")
OLLAMA_URL = os.environ.get("OLLAMA_URL") or "http://localhost:11434"
MODEL = os.environ.get("MODEL") or "qwen3:8b"
MAX_TOKENS = int(os.environ.get("MAX_TOKENS") or 100_000)  # 조사 한 번에 쓸 수 있는 토큰
RECORD_DAYS = int(os.environ.get("RECORD_DAYS") or 90)  # 자세한 조사 기록을 두는 날수
EMBED_MODEL = os.environ.get("EMBED_MODEL") or "bge-m3"


def version():
    """조사할 때 쓴 모델과 코드. 결과가 달라졌을 때 무엇이 바뀌었는지 찾으려고 조사마다 같이 저장한다."""
    files = [*sorted((ROOT / "app").glob("*.py")), ROOT / "docs/rules.md"]
    code = hashlib.sha256(b"".join(f.read_bytes() for f in files)).hexdigest()[:8]
    return {"model": MODEL, "embed_model": EMBED_MODEL, "code": code}
