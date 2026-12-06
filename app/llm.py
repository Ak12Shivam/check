import os, re, json, asyncio, httpx

BASE = os.getenv("LLM_BASE_URL", "http://localhost:3001/v1").rstrip("/")
KEY = os.getenv("LLM_API_KEY", "")
SMART = os.getenv("MODEL_SMART", "auto:smart")
FAST = os.getenv("MODEL_FAST", "auto:fast")
SEARCH = os.getenv("MODEL_SEARCH", "gemini-2.5-flash")
FALLBACKS = [m.strip() for m in os.getenv("MODEL_FALLBACK", "").split(",") if m.strip()]
_sem = asyncio.Semaphore(int(os.getenv("LLM_CONCURRENCY", "4")))


def _retry_delay(text, attempt):
    """Honor short provider retry hints (e.g. RPM windows), otherwise exponential backoff."""
    m = re.search(r"retry in (\d+(?:\.\d+)?)s", text or "", re.I)
    if m:
        sec = float(m.group(1))
        return min(sec + 1.0, 65.0) if sec <= 65.0 else None
    return min(5.0 * (attempt + 1), 30.0)


async def chat(messages, model=SMART, temperature=0.7, max_tokens=3000, tools=None):
    models = [model] + ([] if tools else [m for m in FALLBACKS if m != model])
    last = None
    for idx, active_model in enumerate(models):
        body = {"model": active_model, "messages": messages,
                "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            body["tools"] = tools
        for attempt in range(4):
            try:
                async with _sem:
                    async with httpx.AsyncClient(timeout=240) as c:
                        r = await c.post(f"{BASE}/chat/completions",
                                         headers={"Authorization": f"Bearer {KEY}"}, json=body)
            except httpx.HTTPError as e:
                last = e
                delay = min(5.0 * (attempt + 1), 20.0)
            else:
                if r.status_code == 429 or r.status_code >= 500:
                    last = RuntimeError(f"{r.status_code}: {r.text[:200]}")
                    delay = _retry_delay(r.text, attempt)
                    # Daily quota exhausted or long cooldown: switch to fallback model immediately
                    if delay is None and idx + 1 < len(models):
                        break
                    if delay is None:
                        raise last
                elif r.status_code >= 400:
                    raise RuntimeError(f"LLM request rejected ({r.status_code}): {r.text[:300]}")
                else:
                    try:
                        msg = r.json()["choices"][0]["message"]
                        txt = re.sub(r"<thought>.*?</thought>", "", msg.get("content") or "", flags=re.S)
                        return txt.strip()
                    except Exception:
                        last = RuntimeError(f"Unexpected LLM response: {r.text[:200]}")
                        delay = 5.0 * (attempt + 1)
            await asyncio.sleep(delay)
    raise RuntimeError(f"LLM failed after retries: {last}")


def extract_json(text):
    text = re.sub(r"```(?:json)?", "", text or "")
    s, e = text.find("{"), text.rfind("}")
    if s == -1 or e <= s:
        raise ValueError("no JSON object found")
    return json.loads(text[s:e + 1])


async def chat_json(messages, model=SMART, temperature=0.4, max_tokens=3000):
    """Always returns a dict, or raises after 3 attempts."""
    msgs = list(messages)
    for _ in range(3):
        out = await chat(msgs, model, temperature, max_tokens)
        try:
            data = extract_json(out)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        msgs = msgs + [
            {"role": "assistant", "content": out},
            {"role": "user", "content": "That was not a valid JSON object. Reply again with ONLY one JSON object, no other text."},
        ]
    raise ValueError("Model did not return a valid JSON object")
