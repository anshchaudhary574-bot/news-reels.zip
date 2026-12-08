"""Slide photos from Wikipedia / Wikimedia Commons - free licences only, with credit.

For each scene the script names ONE real person/place/institution (its English Wikipedia
article title). We take that article's main image, but only if it is hosted on Commons under
a licence that allows reuse (public domain, CC0, CC BY, CC BY-SA, GODL-India). Anything else
(non-free, NC/ND, logos/SVG, disambiguation pages, not found) -> no photo, the slide keeps its icon.
"""
import html
import re
import subprocess
from pathlib import Path

import requests

from .util import log

UA = {"User-Agent": "newsreel/1.0 (https://github.com/anshchaudhary574-bot/news-reels.zip; news reels bot)"}
WIKI = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
W, H = 1080, 1920

_OK = re.compile(r"^(cc0|cc[ -]by(-sa)?([ -]\d(\.\d)?)?([ -][a-z]{2,3})?|public domain|pd([ -].*)?|godl.*)$", re.I)


def licence_ok(name):
    n = (name or "").strip()
    if not n or re.search(r"\b(nc|nd)\b", n, re.I):
        return False
    return bool(_OK.match(n))


def _plain(s, limit=60):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit].rstrip(" ,;")


def lookup(title):
    """Wikipedia article title -> {"url", "credit", "file"} or None."""
    r = requests.get(WIKI, headers=UA, timeout=20, params={
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
        "prop": "pageimages|pageprops", "piprop": "name", "titles": title})
    pages = r.json().get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or "disambiguation" in (pages[0].get("pageprops") or {}):
        return None
    fname = pages[0].get("pageimage")
    if not fname or fname.lower().endswith(".svg") or re.search(r"logo|wordmark|icon|emblem|symbol|flag_of",
                                                                  fname, re.I):
        return None
    r = requests.get(COMMONS, headers=UA, timeout=20, params={
        "action": "query", "format": "json", "formatversion": 2, "prop": "imageinfo",
        "iiprop": "url|extmetadata|mime", "iiurlwidth": 2400, "titles": "File:" + fname})
    cp = r.json().get("query", {}).get("pages", [])
    if not cp or cp[0].get("missing") or not cp[0].get("imageinfo"):
        return None            # not on Commons = local non-free file on Wikipedia
    info = cp[0]["imageinfo"][0]
    meta = {k: (v or {}).get("value", "") for k, v in (info.get("extmetadata") or {}).items()}
    lic = _plain(meta.get("LicenseShortName"), 40)
    if str(meta.get("NonFree", "")).lower() == "true" or not licence_ok(lic):
        log.info("Photo skipped for %r: licence %r", title, lic)
        return None
    if info.get("mime") not in ("image/jpeg", "image/png", "image/webp"):
        return None
    artist = _plain(meta.get("Artist"), 45)
    credit = f"Photo: {artist + ' / ' if artist else ''}{lic} / Wikimedia Commons"
    return {"url": info.get("thumburl") or info.get("url"), "credit": credit, "file": fname}


def download(url, out_png):
    """Download and crop to a 1080x1920 PNG (fills the screen, centred)."""
    raw = Path(str(out_png) + ".src")
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    raw.write_bytes(r.content)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-frames:v", "1",
                    "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                    str(out_png)], check=True)
    raw.unlink(missing_ok=True)
    return str(out_png)


def attach(videos, out_dir):
    """Add photo_path / photo_credit to every scene that names a subject. Never raises."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache, found, wanted = {}, 0, 0
    for v in videos:
        for sc in v.get("scenes", []):
            title = (sc.get("photo") or "").strip()
            if not title:
                continue
            wanted += 1
            if title not in cache:
                try:
                    hit = lookup(title)
                    if hit:
                        png = out_dir / (re.sub(r"[^A-Za-z0-9]+", "_", hit["file"])[:60] + ".png")
                        if not png.exists():
                            download(hit["url"], png)
                        hit["path"] = str(png)
                    cache[title] = hit
                except Exception as e:  # noqa: BLE001
                    log.warning("Photo for %r failed: %s", title, e)
                    cache[title] = None
            hit = cache[title]
            if hit:
                sc["photo_path"], sc["photo_credit"] = hit["path"], hit["credit"]
                found += 1
    # every slide gets a photo: a slide without its own (question/outro, or nothing free on
    # Wikipedia) reuses the nearest earlier photo of the same video, else the next one
    filled = 0
    for v in videos:
        scenes = v.get("scenes", [])
        have = [i for i, sc in enumerate(scenes) if sc.get("photo_path")]
        if not have:
            continue
        for i, sc in enumerate(scenes):
            if sc.get("photo_path"):
                continue
            prev = [j for j in have if j < i]
            src = scenes[prev[-1] if prev else have[0]]
            sc["photo_path"], sc["photo_credit"] = src["photo_path"], src.get("photo_credit", "")
            filled += 1
    total = sum(len(v.get("scenes", [])) for v in videos)
    with_photo = sum(1 for v in videos for sc in v.get("scenes", []) if sc.get("photo_path"))
    log.info("Photos: %d own photos for %d named subjects; %d slides reuse the story's photo; "
             "%d of %d slides have a photo", found, wanted, filled, with_photo, total)
    return with_photo, total
