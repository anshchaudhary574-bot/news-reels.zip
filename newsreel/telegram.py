"""Telegram bot delivery: videos, ready-to-copy captions, reminders, daily report."""
import html
import os

import requests

from .util import env, log, retry

API = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org") + "/bot{token}/{method}"


def esc(s):
    return html.escape(str(s), quote=False)


class Telegram:
    def __init__(self):
        self.token = env("TELEGRAM_BOT_TOKEN", required=True)
        self.chat_id = env("TELEGRAM_CHAT_ID") or self.detect_chat_id()
        if not self.chat_id:
            raise RuntimeError("TELEGRAM_CHAT_ID not set and could not be detected — send any message to your bot first")

    def _call(self, method, files=None, timeout=60, **data):
        def go():
            r = requests.post(API.format(token=self.token, method=method), data=data, files=files, timeout=timeout)
            j = r.json()
            if not j.get("ok"):
                raise RuntimeError(f"Telegram {method}: {j.get('description')}")
            return j["result"]
        return retry(go, tries=3, wait=5, what=f"telegram {method}")

    def detect_chat_id(self):
        r = requests.get(API.format(token=self.token, method="getUpdates"), timeout=30).json()
        for u in reversed(r.get("result", [])):
            msg = u.get("message") or u.get("channel_post") or {}
            if msg.get("chat", {}).get("id"):
                return str(msg["chat"]["id"])
        return None

    def text(self, text, html_mode=True):
        out = []
        for i in range(0, len(text), 4000):
            part = text[i:i + 4000]
            kw = {"parse_mode": "HTML"} if html_mode else {}
            out.append(self._call("sendMessage", chat_id=self.chat_id, text=part,
                                  disable_web_page_preview="true", **kw))
        return out

    def video(self, path, caption="", duration=None):
        with open(path, "rb") as f:
            res = self._call("sendVideo", files={"video": (os.path.basename(path), f, "video/mp4")}, timeout=300,
                             chat_id=self.chat_id, caption=caption[:1024], parse_mode="HTML",
                             supports_streaming="true", width=1080, height=1920,
                             **({"duration": int(duration)} if duration else {}))
        vid = res.get("video") or res.get("document") or {}
        return vid.get("file_id")

    def video_by_id(self, file_id, caption=""):
        return self._call("sendVideo", chat_id=self.chat_id, video=file_id, caption=caption[:1024], parse_mode="HTML")


def caption_block(v):
    """The exact text to paste into Instagram (sent as plain text for easy copying)."""
    cap = v.get("ig_caption", "").strip()
    tags = " ".join(v.get("hashtags", []))
    return f"{cap}\n\n{tags}".strip()


def safe_send(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        log.error("Telegram send failed: %s", e)
        return None
