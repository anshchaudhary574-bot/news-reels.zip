"""Phase 2: official Instagram Graph API posting (Reels). OFF until auto_post: true.

Needs (GitHub Secrets): IG_USER_ID, IG_ACCESS_TOKEN. Optional: GRAPH_API_VERSION.
Flow: create REELS container (resumable) -> upload local file -> wait until FINISHED -> publish.
"""
import os
import time

import requests

from .util import env, log

GRAPH = "https://graph.facebook.com/{ver}"
RUPLOAD = "https://rupload.facebook.com/ig-api-upload/{ver}/{container}"


class Instagram:
    def __init__(self):
        self.uid = env("IG_USER_ID", required=True)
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

    def post_reel(self, path, caption):
        if self.quota_left() <= 0:
            raise RuntimeError("Instagram daily publishing limit reached")
        r = requests.post(f"{self.base}/{self.uid}/media", timeout=60, data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption,
            "share_to_feed": "true", "access_token": self.token})
        container = self._check(r)["id"]
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            r = requests.post(RUPLOAD.format(ver=self.ver, container=container), data=f, timeout=600,
                              headers={"Authorization": f"OAuth {self.token}", "offset": "0",
                                       "file_size": str(size)})
        if r.status_code != 200:
            raise RuntimeError(f"Upload failed {r.status_code}: {r.text[:300]}")
        for _ in range(60):  # up to ~10 min
            time.sleep(10)
            s = self._check(requests.get(f"{self.base}/{container}", timeout=30,
                                         params={"fields": "status_code,status", "access_token": self.token}))
            if s.get("status_code") == "FINISHED":
                break
            if s.get("status_code") in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram processing failed: {s.get('status')}")
        else:
            raise RuntimeError("Instagram processing timed out")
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
