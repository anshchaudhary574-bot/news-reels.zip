"""Minimal Gemini REST client (free tier). Returns parsed JSON.

Free-tier limits are per model, so when one model is busy or out of daily quota
the client moves on to the next model instead of giving up.
"""
import json
import re
import time

import requests

from .util import env, log

BASE = "https://generativelanguage.googleapis.com/v1beta"
API = BASE + "/models/{model}:generateContent"

# Tried in order. More text models are discovered from your key if these run out.
DEFAULT_MODELS = ["gemini-flash-latest", "gemini-3-flash", "gemini-flash-lite-latest", "gemini-2.5-flash"]
_SKIP_WORDS = ("image", "tts", "audio", "live", "embedding", "vision", "learnlm", "computer-use", "robotics")

_working_model = None
_dead = {}          # model -> reason (not found / out of daily quota) for this run
_discovered = None


def _discover(key):
    """Ask Google which flash models this key can use (only if the defaults run out)."""
    global _discovered
    if _discovered is not None:
        return _discovered
    _discovered = []
    try:
        r = requests.get(BASE + "/models", params={"pageSize": 1000}, timeout=30, headers={"x-goog-api-key": key})
        for m in r.json().get("models", []):
            name = m.get("name", "").replace("models/", "")
            if ("flash" in name and "generateContent" in m.get("supportedGenerationMethods", [])
                    and not any(w in name for w in _SKIP_WORDS)):
                _discovered.append(name)
        _discovered.sort(key=lambda n: ("lite" in n, n), reverse=False)
        log.info("Gemini models available to this key: %s", ", ".join(_discovered[:12]))
    except Exception as e:  # noqa: BLE001
        log.warning("Could not list Gemini models: %s", e)
    return _discovered


def _candidates(key):
    custom = env("GEMINI_MODEL")
    order = ([_working_model] if _working_model else []) + ([custom] if custom else []) + DEFAULT_MODELS
    seen = []
    for m in order:
        if m and m not in seen and m not in _dead:
            seen.append(m)
            yield m
    for m in _discover(key):
        if m not in seen and m not in _dead:
            seen.append(m)
            yield m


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


def generate_json(prompt: str, temperature: float = 0.5, max_wait: int = 120):
    """Send prompt, get JSON back. Moves to another model when one is missing, busy or out of quota."""
    global _working_model
    key = env("GEMINI_API_KEY", required=True)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
    }
    last_err = None
    for model in _candidates(key):
        waited = 0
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
                _dead[model] = "not found"
                last_err = RuntimeError(f"model {model} not found")
                break
            if r.status_code == 429 and ("PerDay" in r.text or "per day" in r.text.lower()):
                log.warning("Gemini model %s: daily free quota used up, trying next model", model)
                _dead[model] = "daily quota used"
                if _working_model == model:
                    _working_model = None
                last_err = RuntimeError(f"{model}: daily quota used up")
                break
            if r.status_code in (429, 500, 503):
                delay = 20
                m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
                if m:
                    delay = int(m.group(1)) + 2
                if waited + delay > max_wait:
                    log.warning("Gemini model %s still busy (%s), trying next model", model, r.status_code)
                    last_err = RuntimeError(f"Gemini busy/limit reached: {r.status_code} {r.text[:300]}")
                    break
                log.warning("Gemini %s %s, waiting %ss", model, r.status_code, delay)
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
            if _working_model != model:
                log.info("Gemini model in use: %s", model)
            _working_model = model
            return result
    raise last_err or RuntimeError("Gemini failed: no model left with free quota today")
