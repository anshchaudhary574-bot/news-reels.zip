"""Minimal Gemini REST client (free tier). Returns parsed JSON."""
import json
import re
import time

import requests

from .util import env, log

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Tried in order. The first one that exists for your key is used.
DEFAULT_MODELS = ["gemini-flash-latest", "gemini-3-flash", "gemini-2.5-flash", "gemini-flash-lite-latest"]

_working_model = None


def _models():
    custom = env("GEMINI_MODEL")
    return ([custom] if custom else []) + [m for m in DEFAULT_MODELS if m != custom]


def _extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def generate_json(prompt: str, temperature: float = 0.5, max_wait: int = 240):
    """Send prompt, get JSON back. Handles model fallback and free-tier 429s."""
    global _working_model
    key = env("GEMINI_API_KEY", required=True)
    models = [_working_model] if _working_model else _models()
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
    }
    waited = 0
    last_err = None
    for model in models:
        for attempt in range(6):
            try:
                r = requests.post(API.format(model=model), json=body, timeout=180,
                                  headers={"x-goog-api-key": key})
            except requests.RequestException as e:
                last_err = e
                time.sleep(5)
                continue
            if r.status_code == 404 or (r.status_code == 400 and "not found" in r.text.lower()):
                log.info("Gemini model %s not available, trying next", model)
                last_err = RuntimeError(f"model {model} not found")
                break
            if r.status_code in (429, 500, 503):
                delay = 20
                m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
                if m:
                    delay = int(m.group(1)) + 2
                if waited + delay > max_wait:
                    raise RuntimeError(f"Gemini busy/limit reached: {r.status_code} {r.text[:300]}")
                log.warning("Gemini %s, waiting %ss", r.status_code, delay)
                time.sleep(delay)
                waited += delay
                continue
            if r.status_code != 200:
                raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:500]}")
            data = r.json()
            try:
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                result = _extract_json(text)
            except (KeyError, IndexError, json.JSONDecodeError) as e:
                last_err = RuntimeError(f"Gemini gave unreadable output: {e}")
                log.warning("%s", last_err)
                time.sleep(3)
                continue
            _working_model = model
            return result
    raise last_err or RuntimeError("Gemini failed")
