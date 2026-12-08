"""Phase 2: official Instagram Graph API posting (Reels). OFF until auto_post: true.

Needs (GitHub Secrets): IG_ACCESS_TOKEN + the account's user-ID secret (IG_USER_ID, or the name
set as ig_user_id_secret in the account config, e.g. IG_USER_ID_POLITICS). Optional: GRAPH_API_VERSION.
Flow: create REELS container (resumable) -> upload local file (retried) -> wait until FINISHED -> publish.
If Meta refuses the file, an Instagram-spec copy is made and uploaded once more into a new container.
"""
import datetime as dt
import os
import subprocess
import tempfile
import time

import requests

from .util import env, log

GRAPH = "https://graph.facebook.com/{ver}"
COVER_MS = 1500   # cover = the frame at 1.5 s (title fully shown); frame 0 is still blank
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/{ver}/{container}"


class Instagram:
    def __init__(self, uid_secret="IG_USER_ID", ai_label=False):
        self.uid = env(uid_secret, required=True)
        self.ai_label = ai_label
        self.token = env("IG_ACCESS_TOKEN", required=True)
        self.ver = env("GRAPH_API_VERSION", "v23.0")
        self.base = GRAPH.format(ver=self.ver)

    def _check(self, r):
        j = r.json() if r.content else {}
        if r.status_code != 200 or "error" in j:
            raise RuntimeError(f"Instagram API {r.status_code}: {j.get('error', j)}")
        return j

    def quota_left(self):
        r = requests.get(f"{self.base}/{self.uid}/content_publishing_limit",
                         params={"fields": "quota_usage,config", "access_token": self.token}, timeout=30)
        j = self._check(r)
        d = (j.get("data") or [{}])[0]
        total = (d.get("config") or {}).get("quota_total", 50)
        return total - d.get("quota_usage", 0)

    # ---- one attempt = new container -> upload bytes (retried) -> wait -> publish
    def _container(self, caption):
        data = {"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                "share_to_feed": "true", "thumb_offset": str(COVER_MS), "access_token": self.token}
        if self.ai_label:
            data["is_ai_generated"] = "true"   # Instagram's "AI info" label
        r = requests.post(f"{self.base}/{self.uid}/media", timeout=60, data=data)
        if self.ai_label and r.status_code != 200 and "is_ai_generated" in r.text:
            # this API version does not know the label yet: post without it rather than fail
            log.warning("AI label not accepted by the API (%s) - posting without it", r.text[:200])
            data.pop("is_ai_generated")
            r = requests.post(f"{self.base}/{self.uid}/media", timeout=60, data=data)
        return self._check(r)["id"]

    def _upload(self, container, path, tries=3):
        """Upload the file into the container. Meta's upload server often refuses the first
        try with ProcessingFailedError and accepts the same upload a few seconds later."""
        size = os.path.getsize(path)
        last = ""
        for i in range(tries):
            with open(path, "rb") as f:
                r = requests.post(RUPLOAD.format(ver=self.ver, container=container), data=f, timeout=600,
                                  headers={"Authorization": f"OAuth {self.token}", "offset": "0",
                                           "file_size": str(size)})
            if r.status_code == 200:
                return
            last = f"{r.status_code}: {r.text[:300]}"
            log.warning("Instagram upload try %d/%d failed: %s", i + 1, tries, last)
            time.sleep(5 * (i + 1))
        raise UploadRefused(f"Upload failed {last}")

    def _wait(self, container):
        for _ in range(60):  # up to ~10 min
            time.sleep(10)
            s = self._check(requests.get(f"{self.base}/{container}", timeout=30,
                                         params={"fields": "status_code,status", "access_token": self.token}))
            if s.get("status_code") == "FINISHED":
                return
            if s.get("status_code") in ("ERROR", "EXPIRED"):
                raise UploadRefused(f"Instagram processing failed: {s.get('status')}")
        raise RuntimeError("Instagram processing timed out")

    def already_posted(self, caption, hours=30):
        """Permalink of a post from the last `hours` with the same caption, else None.
        Stops a manual re-run (or a late slot) from posting the same Reel twice."""
        try:
            r = requests.get(f"{self.base}/{self.uid}/media", timeout=30, params={
                "fields": "caption,timestamp,permalink", "limit": 25, "access_token": self.token})
            items = self._check(r).get("data", [])
        except Exception as e:  # noqa: BLE001
            log.warning("Could not check recent posts (%s) — posting anyway", e)
            return None
        key = _norm(caption)
        cutoff = time.time() - hours * 3600
        for m in items:
            ts = m.get("timestamp", "")
            try:
                t = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").timestamp()
            except ValueError:
                t = time.time()
            if t >= cutoff and _norm(m.get("caption", "")) == key:
                return m.get("permalink") or m.get("id")
        return None

    def post_reel(self, path, caption):
        dup = self.already_posted(caption)
        if dup:
            log.info("Already posted: %s", dup)
            return {"media_id": None, "permalink": dup, "already_posted": True}
        if self.quota_left() <= 0:
            raise RuntimeError("Instagram daily publishing limit reached")
        try:
            container = self._container(caption)
            self._upload(container, path)
            self._wait(container)
        except UploadRefused as e:
            # Meta refused the file: make an Instagram-spec copy and try once more in a new container
            log.warning("Instagram refused the video (%s) — re-encoding to Instagram spec and retrying", e)
            safe = instagram_safe_copy(path)
            container = self._container(caption)
            self._upload(container, safe)
            self._wait(container)
        pub = self._check(requests.post(f"{self.base}/{self.uid}/media_publish", timeout=60,
                                        data={"creation_id": container, "access_token": self.token}))
        media_id = pub["id"]
        try:
            link = self._check(requests.get(f"{self.base}/{media_id}", timeout=30,
                                            params={"fields": "permalink", "access_token": self.token})).get("permalink")
        except Exception:  # noqa: BLE001
            link = None
        log.info("Posted reel %s %s", media_id, link)
        return {"media_id": media_id, "permalink": link}


def _norm(s):
    return " ".join(str(s or "").split()).lower()


class UploadRefused(RuntimeError):
    """Meta accepted the request but refused (or could not process) the video file."""


def instagram_safe_copy(path):
    """Re-encode to Instagram's Reels spec: H.264 main profile, steady 5 Mbps, 2-second
    keyframes, AAC 128 kbps / 48 kHz stereo, 1080x1920, 30 fps, faststart."""
    out = os.path.join(tempfile.mkdtemp(prefix="igsafe_"), "reel_ig.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
           "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30",
           "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "main", "-level", "4.0",
           "-b:v", "5M", "-maxrate", "5M", "-bufsize", "10M", "-g", "60", "-keyint_min", "60",
           "-sc_threshold", "0", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    log.info("Instagram-safe copy: %s (%.1f MB)", out, os.path.getsize(out) / 1e6)
    return out
