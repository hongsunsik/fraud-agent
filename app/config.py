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
EMBED_MODEL = os.environ.get("EMBED_MODEL") or "bge-m3"
