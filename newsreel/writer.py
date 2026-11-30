"""Write the 6 reel scripts (1 roundup + 5 single-story) with Gemini."""
import re
import time

from . import gemini
from .icons import ICON_NAMES
from .util import log

RULES = """STRICT RULES:
- Use ONLY facts present in the SOURCE MATERIAL. Never invent numbers, names, dates or quotes.
- If a figure comes from reports, say so: in Hindi voice "रिपोर्ट्स के मुताबिक", in caption "reports ke mutabik".
- Do NOT convert currencies or do your own maths. Use numbers exactly as the source gives them.
- Neutral, factual tone. No opinions about people, no rumours, no clickbait lies.
- "voice": natural spoken Hindi in DEVANAGARI script, for a male narrator. Write English words in
  Devanagari as Indians say them (AI -> एआई, startup -> स्टार्टअप, chip -> चिप, Google -> गूगल).
  Write numbers as Hindi words so they are spoken correctly (1,800 -> अठारह सौ, 2.5 -> ढाई,
  150 million -> एक सौ पचास मिलियन, 2026 -> दो हज़ार छब्बीस).
- "caption": the SAME sentence in Hinglish (Roman script), short and punchy, max 18 words, digits allowed.
- "highlight": 1-3 important words copied exactly from the caption.
- "icon": one of: {icons}
- "stat": only when the scene has a key number from the source: {{"value": "₹1,800 Cr", "label": "max 4 words"}}; else null.
"""

SINGLE_PROMPT = """You write a 30-40 second Hindi Instagram reel about ONE news story for the
account "{account}" ({niche}).

Structure (scenes in this order):
1. hook  - 1 sentence that makes people stop scrolling (based on a real fact).
2. point - 2 or 3 scenes, the key facts (what happened, who, numbers).
3. why   - 1 scene, why it matters for India / for normal people.
4. question - 1 scene, a question for viewers to answer in comments.
Total voice length 80-100 Hindi words.

{rules}

Also write:
- "title": on-screen title in Hinglish, max 6 words.
- "ig_caption": Instagram caption in Hinglish, 3-5 short lines, include "Source: <outlet names>" line and a comment CTA. No hashtags inside.
- "hashtags": 6-10 relevant hashtags (with #).

SOURCE MATERIAL
Headline: {headline}
Outlets covering it: {outlets}
Article text:
{source_text}
Other headlines:
{headlines_text}

Return JSON:
{{"title": str, "scenes": [{{"type": "hook|point|why|question", "voice": str, "caption": str,
"highlight": [str], "icon": str, "stat": {{"value": str, "label": str}} | null}}],
"ig_caption": str, "hashtags": [str]}}"""

ROUNDUP_PROMPT = """You write a 60-75 second Hindi Instagram reel that covers today's TOP 5 news
stories for the account "{account}" ({niche}).

Structure (scenes in this order):
1. hook  - 1 sentence: "aaj ki 5 badi tech/AI khabrein" style opener with energy.
2. story - exactly 5 scenes, one per story in the given order, about 25-30 Hindi words each:
   what happened + the one most important fact. Each story scene also has "headline":
   Hinglish, max 6 words.
3. outro - 1 sentence: follow the account for daily updates + which story they liked most (comment).
Total voice length 160-190 Hindi words.

{rules}

Also write:
- "title": on-screen title in Hinglish, max 6 words (e.g. "Aaj ki Top 5 Tech News").
- "ig_caption": Hinglish caption listing the 5 stories as numbered one-liners + comment CTA. No hashtags inside.
- "hashtags": 8-12 relevant hashtags (with #).

SOURCE MATERIAL
{stories}

Return JSON:
{{"title": str, "scenes": [{{"type": "hook|story|outro", "headline": str (story only), "voice": str,
"caption": str, "highlight": [str], "icon": str, "stat": {{"value": str, "label": str}} | null}}],
"ig_caption": str, "hashtags": [str]}}"""


def _rules():
    return RULES.format(icons=", ".join(ICON_NAMES))


_SCREEN_OK = re.compile(r"[^\x20-\x7E\u00C0-\u017F\u20B9\u2013\u2014\u2018\u2019\u201C\u201D\u2022]")


def screen(text):
    """On-screen text: keep characters the video fonts can draw (drops emoji/Devanagari)."""
    return re.sub(r"\s{2,}", " ", _SCREEN_OK.sub("", text or "")).strip()


def _clean_video(v, kind):
    scenes = []
    for s in v.get("scenes", []):
        voice = (s.get("voice") or "").strip()
        cap = screen(s.get("caption"))
        if not voice or not cap:
            continue
        icon = s.get("icon") if s.get("icon") in ICON_NAMES else "spark"
        stat = s.get("stat") if isinstance(s.get("stat"), dict) and screen(str(s["stat"].get("value"))) else None
        if stat:
            stat = {"value": screen(str(stat["value"])), "label": screen(str(stat.get("label") or ""))}
        hl = [h for h in (s.get("highlight") or []) if isinstance(h, str) and h.lower() in cap.lower()][:3]
        scenes.append({"type": s.get("type", "point"), "voice": voice, "caption": cap, "highlight": hl,
                       "icon": icon, "stat": stat, "headline": screen(s.get("headline"))})
    if len(scenes) < 3:
        raise ValueError(f"{kind} script too short ({len(scenes)} scenes)")
    tags = [t if t.startswith("#") else "#" + t for t in (v.get("hashtags") or []) if t]
    return {"title": screen(v.get("title")), "scenes": scenes,
            "ig_caption": (v.get("ig_caption") or "").strip(), "hashtags": tags}


def _story_block(s):
    return (f"Headline: {s['headline']}\nOutlets: {', '.join(s['outlets'][:8])}\n"
            f"Article text:\n{s['source_text'][:5000] or '(not available)'}\n"
            f"Other headlines:\n{s['headlines_text'][:1500]}")


def write_single(story, cfg):
    prompt = SINGLE_PROMPT.format(account=cfg["display_name"], niche=cfg["niche_description"].strip(),
                                  rules=_rules(), headline=story["headline"],
                                  outlets=", ".join(story["outlets"][:8]),
                                  source_text=story["source_text"][:9000] or "(not available - use headlines only)",
                                  headlines_text=story["headlines_text"])
    return _clean_video(gemini.generate_json(prompt, temperature=0.6), "single")


def write_roundup(stories, cfg):
    blocks = "\n\n".join(f"STORY {i + 1}\n{_story_block(s)}" for i, s in enumerate(stories))
    prompt = ROUNDUP_PROMPT.format(account=cfg["display_name"], niche=cfg["niche_description"].strip(),
                                   rules=_rules(), stories=blocks)
    v = _clean_video(gemini.generate_json(prompt, temperature=0.6), "roundup")
    return v


# ------------------------------------------------------------------ fact check
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _nums(text):
    out = set()
    for m in _NUM.findall(text or ""):
        n = m.replace(",", "").rstrip(".")
        if n:
            out.add(n)
    return out


def check_numbers(video, source_text):
    """Every number shown on screen must appear somewhere in the source material."""
    src = _nums(source_text)
    flags = []
    for sc in video["scenes"]:
        shown = sc["caption"] + " " + ((sc["stat"] or {}).get("value", "") if sc["stat"] else "")
        for n in _nums(shown):
            if n in {"1", "2", "3", "4", "5"} and sc["type"] in ("hook", "story", "outro"):
                continue  # "top 5", "story 3" etc.
            if n not in src:
                flags.append(f"'{n}' in: {sc['caption'][:70]}")
    return flags


def write_all(stories, cfg):
    """Returns list of 6 video dicts: index 0 roundup, 1..5 singles."""
    videos = []
    all_src = "\n".join(s["source_text"] + "\n" + s["headlines_text"] for s in stories)
    rv = write_roundup(stories, cfg)
    rv.update(kind="roundup", index=0, story_ranks=[s["rank"] for s in stories],
              flags=check_numbers(rv, all_src),
              sources=[{"headline": s["headline"], "outlets": s["outlets"],
                        "links": [x["url"] for x in s["sources"][:3]]} for s in stories])
    videos.append(rv)
    for s in stories:
        time.sleep(4)  # stay friendly with free-tier per-minute limits
        try:
            v = write_single(s, cfg)
        except Exception as e:  # noqa: BLE001
            log.error("Script for story %s failed: %s", s["rank"], e)
            videos.append({"kind": "single", "index": s["rank"], "error": str(e), "headline": s["headline"]})
            continue
        v.update(kind="single", index=s["rank"], headline=s["headline"],
                 flags=check_numbers(v, s["source_text"] + "\n" + s["headlines_text"]),
                 sources=[{"headline": s["headline"], "outlets": s["outlets"],
                           "links": [x["url"] for x in s["sources"][:3]]}])
        videos.append(v)
    return videos
