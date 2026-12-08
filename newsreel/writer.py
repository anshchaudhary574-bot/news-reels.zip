"""Write the 6 reel scripts (1 roundup + 5 single-story) with Gemini."""
import json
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
1. hook  - 1 sentence: "{hook}" style opener with energy.
2. story - exactly 5 scenes, one per story in the given order, about 25-30 Hindi words each:
   what happened + the one most important fact. Each story scene also has "headline":
   Hinglish, max 6 words.
3. outro - 1 sentence: follow the account for daily updates + which story they liked most (comment).
Total voice length 160-190 Hindi words.

{rules}

Also write:
- "title": on-screen title in Hinglish, max 6 words (e.g. "{title_example}").
- "ig_caption": Hinglish caption listing the 5 stories as numbered one-liners + comment CTA. No hashtags inside.
- "hashtags": 8-12 relevant hashtags (with #).

SOURCE MATERIAL
{stories}

Return JSON:
{{"title": str, "scenes": [{{"type": "hook|story|outro", "headline": str (story only), "voice": str,
"caption": str, "highlight": [str], "icon": str, "stat": {{"value": str, "label": str}} | null}}],
"ig_caption": str, "hashtags": [str]}}"""


PHOTO_RULE = """- "photo" (every scene): the exact English Wikipedia article title of the ONE real person,
  place, building, product or institution this scene is about, e.g. {examples}. Only someone/
  something NAMED in the source for this story. Prefer a PERSON (CEO, founder, minister) or a
  physical thing (product, building, city) - for a company use its named CEO/founder or its
  headquarters article instead of the company article (company articles show only a logo).
  Never a political party, logo, symbol, event, or a person not named in the source.
  If unsure, use null (the slide then shows an icon)."""


def _rules(cfg=None):
    rules = RULES.format(icons=", ".join(ICON_NAMES))
    if (cfg or {}).get("photos"):
        ex = (cfg or {}).get("photo_examples") or ['"Sundar Pichai"', '"Googleplex"', '"iPhone 16"']
        rules += PHOTO_RULE.format(examples=", ".join(ex)) + "\n"
    extra = ((cfg or {}).get("writer_rules") or "").strip()
    return rules + ("\n" + extra + "\n" if extra else "")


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
        photo = s.get("photo") if isinstance(s.get("photo"), str) else ""
        scenes.append({"type": s.get("type", "point"), "voice": voice, "caption": cap, "highlight": hl,
                       "icon": icon, "stat": stat, "headline": screen(s.get("headline")),
                       "photo": photo.strip()[:80] if photo and photo.lower() != "null" else ""})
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
                                  rules=_rules(cfg), headline=story["headline"],
                                  outlets=", ".join(story["outlets"][:8]),
                                  source_text=story["source_text"][:9000] or "(not available - use headlines only)",
                                  headlines_text=story["headlines_text"])
    return _clean_video(gemini.generate_json(prompt, temperature=0.6), "single")


def write_roundup(stories, cfg):
    blocks = "\n\n".join(f"STORY {i + 1}\n{_story_block(s)}" for i, s in enumerate(stories))
    prompt = ROUNDUP_PROMPT.format(account=cfg["display_name"], niche=cfg["niche_description"].strip(),
                                   rules=_rules(cfg), stories=blocks,
                                   hook=cfg.get("roundup_hook", "aaj ki 5 badi tech/AI khabrein"),
                                   title_example=cfg.get("roundup_title_example", "Aaj ki Top 5 Tech News"))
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


REVIEW_PROMPT = """You are a strict, politically neutral news standards editor in India.
Check this Instagram reel script against the source material and the rules.

Flag ONLY real problems:
- a claim/allegation/criticism stated as fact or not attributed to who said it
- opinion, judgement words, mocking, or a one-sided framing for or against any party/leader
- predictions about elections, opinion/exit poll numbers
- religion/caste/community framing that the source does not require
- a fact, name or number not supported by the source
- a viewer question that invites a party fight ("kaun sahi hai", "kise vote denge")
Wording that is neutral and attributed is fine. Do not flag style or grammar.

RULES THE WRITER HAD TO FOLLOW
{rules}

SCRIPT
{script}

SOURCE MATERIAL
{source}

Return JSON: {{"ok": true|false, "issues": [short English description, max 3]}}"""


def review_neutrality(video, source_text, cfg):
    """Second AI pass for sensitive accounts. Returns a list of flags (empty = fine).
    If the check itself fails, that is a flag too, so the video is not auto-posted."""
    script = {"title": video.get("title"), "ig_caption": video.get("ig_caption"),
              "scenes": [{"type": sc["type"], "voice": sc["voice"], "caption": sc["caption"]}
                         for sc in video["scenes"]]}
    try:
        res = gemini.generate_json(REVIEW_PROMPT.format(
            rules=(cfg.get("writer_rules") or "").strip(),
            script=json.dumps(script, ensure_ascii=False, indent=1),
            source=source_text[:9000]), temperature=0)
    except Exception as e:  # noqa: BLE001
        log.error("Neutrality check failed: %s", e)
        return ["Neutrality check could not run - review manually"]
    if res.get("ok") is True and not res.get("issues"):
        return []
    issues = [str(i)[:160] for i in (res.get("issues") or [])][:3] or ["marked not neutral"]
    return [f"Neutrality: {i}" for i in issues]


def write_all(stories, cfg):
    """Returns list of 6 video dicts: index 0 roundup, 1..5 singles."""
    videos = []
    all_src = "\n".join(s["source_text"] + "\n" + s["headlines_text"] for s in stories)
    rv = write_roundup(stories, cfg)
    rv.update(kind="roundup", index=0, story_ranks=[s["rank"] for s in stories],
              flags=check_numbers(rv, all_src) + (review_neutrality(rv, all_src, cfg)
                                                   if cfg.get("neutrality_check") else []),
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
        src = s["source_text"] + "\n" + s["headlines_text"]
        v.update(kind="single", index=s["rank"], headline=s["headline"],
                 flags=check_numbers(v, src) + (review_neutrality(v, src, cfg)
                                                if cfg.get("neutrality_check") else []),
                 sources=[{"headline": s["headline"], "outlets": s["outlets"],
                           "links": [x["url"] for x in s["sources"][:3]]}])
        videos.append(v)
    return videos
