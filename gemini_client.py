"""
gemini_client.py — Google AI Studio direct API (free tier).

Used by marketing_pipeline._llm and content_generator._chat as PRIMARY route.
Falls through to OpenRouter on failure. Zero cost (1500 req/day free).
"""
import os
import time
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

KEY = os.getenv("GOOGLE_AI_API_KEY", "")
PRIMARY = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")
FALLBACKS = [m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "gemini-2.5-flash,gemini-2.0-flash").split(",") if m.strip()]
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _messages_to_gemini(messages: list) -> tuple[str | None, list]:
    """Convert OpenAI/Anthropic-style messages to Gemini format."""
    sys_msg = None
    contents = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if role == "system":
            sys_msg = content
            continue
        gem_role = "user" if role in ("user", "human") else "model"
        contents.append({"role": gem_role, "parts": [{"text": content}]})
    return sys_msg, contents


def chat(messages: list, max_tokens: int = 2048, temperature: float = 0.7) -> str:
    """Call Gemini with cascade. Raises RuntimeError if all models fail."""
    if not KEY:
        raise RuntimeError("GOOGLE_AI_API_KEY not set")

    sys_msg, contents = _messages_to_gemini(messages)
    payload = {
        "contents": contents,
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
    }
    if sys_msg:
        payload["systemInstruction"] = {"parts": [{"text": sys_msg}]}

    cascade = [PRIMARY] + [m for m in FALLBACKS if m != PRIMARY]
    last_err = None
    for model in cascade:
        try:
            r = requests.post(
                URL.format(model=model),
                params={"key": KEY},
                json=payload,
                timeout=60,
            )
            if r.status_code == 200:
                data = r.json()
                cands = data.get("candidates", [])
                if cands and "content" in cands[0]:
                    parts = cands[0]["content"].get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    if text:
                        print(f"[gemini] {model} ok ({len(text)} chars)")
                        return text
                last_err = f"empty response: {data}"
            elif r.status_code == 429:
                last_err = f"429 quota on {model}"
                print(f"[gemini] {model} quota hit, trying next...")
            else:
                last_err = f"{r.status_code} {r.text[:200]}"
                print(f"[gemini] {model} failed: {last_err}")
        except Exception as e:
            last_err = str(e)
            print(f"[gemini] {model} exception: {e}")
        time.sleep(0.5)

    raise RuntimeError(f"All Gemini models failed. Last: {last_err}")


def is_available() -> bool:
    return bool(KEY)
