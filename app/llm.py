"""LLM과 임베딩 호출. 다른 LLM으로 바꾸려면 chat만 같은 모양으로 다시 만든다."""
import requests

from app import config


def chat(messages, specs):
    res = requests.post(f"{config.OLLAMA_URL}/api/chat", timeout=180, json={
        "model": config.MODEL, "messages": messages, "tools": specs,
        "stream": False, "think": False, "options": {"temperature": 0, "num_ctx": 16384}})
    res.raise_for_status()
    body = res.json()
    # 비용을 재려고 읽은 토큰과 쓴 토큰을 더해 같이 준다
    return body["message"] | {"tokens": body.get("prompt_eval_count", 0) + body.get("eval_count", 0)}


def embed(texts):
    res = requests.post(f"{config.OLLAMA_URL}/api/embed", timeout=120,
                        json={"model": config.EMBED_MODEL, "input": texts})
    res.raise_for_status()
    return res.json()["embeddings"]
