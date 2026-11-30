"""Find today's trending stories for an account.

1. Pull Google News (search + topic feeds) and direct publisher feeds.
2. Group headlines that are about the same story (Gemini, with a simple
   word-overlap fallback).
3. Rank stories by how many DIFFERENT outlets cover them; drop stories with
   fewer than `min_outlets` (single-source safeguard).
4. Fetch article text for the top stories so scripts use real facts only.
"""
import calendar
import html
import re
import time
from urllib.parse import quote_plus, urlparse

import feedparser
import requests

from . import gemini
from .util import log

UA = {"User-Agent": "Mozilla/5.0 (compatible; NewsReelBot/1.0)"}
GN_SEARCH = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={ceid}"
GN_TOPIC = "https://news.google.com/rss/headlines/section/topic/{t}?hl={hl}&gl={gl}&ceid={ceid}"

STOP = set("""a an the and or of to in on for with by from at as is are was were be been this that
these those it its into over after before about new says said will can could may might up out
how why what who when where than more most vs via amid just now get gets launches launch report
reports india indian top latest today news""".split())


# ------------------------------------------------------------------ fetching
def _parse_related(desc_html: str):
    """Google News topic items list other outlets covering the same story."""
    out = []
    for m in re.finditer(r'<a[^>]*>(.*?)</a>(?:&nbsp;|\s)*<font[^>]*>(.*?)</font>', desc_html or "", re.S):
        t = html.unescape(re.sub("<[^>]+>", "", m.group(1))).strip()
        s = html.unescape(re.sub("<[^>]+>", "", m.group(2))).strip()
        if t and s:
            out.append({"title": t, "source": s})
    return out


def _entry_time(e):
    for k in ("published_parsed", "updated_parsed"):
        if e.get(k):
            return calendar.timegm(e[k])
    return None


def _source_from_url(url):
    host = urlparse(url).netloc.lower().replace("www.", "")
    return host.split(":")[0]


def parse_feed(raw: bytes | str, origin: str, feed_url: str = ""):
    d = feedparser.parse(raw)
    items = []
    for e in d.entries:
        title = html.unescape(e.get("title", "")).strip()
        if not title:
            continue
        link = e.get("link", "")
        summary = html.unescape(re.sub("<[^>]+>", " ", e.get("summary", "") or "")).strip()
        if origin == "gnews":
            src = (e.get("source") or {}).get("title") or ""
            if not src and " - " in title:
                src = title.rsplit(" - ", 1)[1]
            if src and title.endswith(" - " + src):
                title = title[: -len(" - " + src)].strip()
            related = _parse_related(e.get("summary", ""))
            summary = ""  # gnews summaries are just link lists
        else:
            src = d.feed.get("title") or _source_from_url(feed_url or link)
            related = []
        items.append({
            "title": title, "source": src.strip(), "url": link, "summary": summary[:600],
            "published": _entry_time(e), "origin": origin, "related": related,
        })
    return items


def _get(url):
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    return r.content


def fetch_all(cfg) -> list:
    gn = cfg.get("google_news", {})
    p = {"hl": gn.get("hl", "en-IN"), "gl": gn.get("gl", "IN"), "ceid": quote_plus(gn.get("ceid", "IN:en"))}
    urls = [("gnews", GN_SEARCH.format(q=quote_plus(q), **p)) for q in gn.get("queries", [])]
    urls += [("gnews", GN_TOPIC.format(t=t, **p)) for t in gn.get("topics", [])]
    urls += [("feed", u) for u in cfg.get("feeds", [])]

    items, ok, failed = [], 0, []
    for origin, url in urls:
        try:
            items += parse_feed(_get(url), origin, url)
            ok += 1
        except Exception as e:  # noqa: BLE001
            failed.append(f"{url[:60]}… ({type(e).__name__})")
    log.info("Feeds: %d ok, %d failed, %d headlines", ok, len(failed), len(items))

    cutoff = time.time() - cfg.get("lookback_hours", 30) * 3600
    fresh = [i for i in items if not i["published"] or i["published"] >= cutoff]
    # de-duplicate identical titles
    seen, uniq = set(), []
    for i in fresh:
        k = re.sub(r"\W+", " ", i["title"].lower()).strip()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(i)
    for n, i in enumerate(uniq):
        i["id"] = n
    return uniq, failed


# ------------------------------------------------------------------ grouping
def _tokens(t):
    return {w for w in re.findall(r"[a-z0-9₹$]+", t.lower()) if w not in STOP and len(w) > 2}


def group_simple(items):
    """Fallback grouping by word overlap."""
    groups = []
    toks = [_tokens(i["title"]) for i in items]
    for idx, t in enumerate(toks):
        best, best_s = None, 0
        for g in groups:
            s = len(t & g["tok"]) / max(1, min(len(t), len(g["tok"])))
            if s > best_s:
                best, best_s = g, s
        if best and best_s >= 0.5 and len(t & best["tok"]) >= 2:
            best["ids"].append(idx)
            best["tok"] |= t
        else:
            groups.append({"ids": [idx], "tok": set(t)})
    return [{"ids": [items[i]["id"] for i in g["ids"]], "headline": items[g["ids"][0]]["title"]} for g in groups]


def outlets_for(group_ids, by_id):
    """Distinct outlets (case-insensitive) -> display name."""
    outs = {}
    for i in group_ids:
        it = by_id[i]
        names = ([it["source"]] if it["source"] else []) + [r["source"] for r in it["related"]]
        for n in names:
            outs.setdefault(n.strip().lower(), n.strip())
    return outs


GROUP_PROMPT = """You are a news editor for an Instagram news account.
Account niche: {niche}

Below are today's headlines with ids and outlet names. Tasks:
1. Group headlines that report the SAME specific event/story.
2. Keep only groups that fit the niche.
3. Drop stories already covered on previous days (list below), unless there is a clearly new development.
4. Return up to 12 groups, most important first.

Previously covered (last days):
{history}

Headlines:
{lines}

Return JSON: {{"groups": [{{"ids": [int,...], "headline": "short neutral English headline"}}]}}"""


def group_with_gemini(items, cfg, history):
    lines = "\n".join(f'{i["id"]}. {i["title"]} [{i["source"]}]' for i in items[:300])
    prompt = GROUP_PROMPT.format(niche=cfg["niche_description"].strip(), lines=lines,
                                 history="\n".join(f"- {h}" for h in history[-30:]) or "- none")
    res = gemini.generate_json(prompt, temperature=0.2)
    valid = {i["id"] for i in items}
    groups = []
    for g in res.get("groups", []):
        ids = [int(x) for x in g.get("ids", []) if int(x) in valid]
        if ids:
            groups.append({"ids": ids, "headline": g.get("headline") or ""})
    return groups


# ------------------------------------------------------------------ article text
def fetch_article_text(url: str, limit=4000) -> str:
    if not url or "news.google.com" in url:
        return ""
    try:
        import trafilatura
        raw = _get(url).decode("utf-8", "ignore")
        text = trafilatura.extract(raw, include_comments=False, include_tables=False) or ""
        return text[:limit]
    except Exception as e:  # noqa: BLE001
        log.info("Article fetch failed %s: %s", url[:70], e)
        return ""


def build_story(group, by_id, rank):
    members = [by_id[i] for i in group["ids"]]
    outs = list(outlets_for(group["ids"], by_id).values())
    sources, texts = [], []
    for m in sorted(members, key=lambda x: x["origin"] != "feed"):
        if m["origin"] == "feed" and len(texts) < 3:
            t = fetch_article_text(m["url"])
            if t:
                texts.append(f'[{m["source"]}] {m["title"]}\n{t}')
        sources.append({"title": m["title"], "source": m["source"], "url": m["url"]})
    headlines = [f'[{m["source"]}] {m["title"]}. {m["summary"]}'.strip() for m in members]
    for m in members:
        headlines += [f'[{r["source"]}] {r["title"]}' for r in m["related"]]
    return {
        "rank": rank,
        "headline": group["headline"] or members[0]["title"],
        "outlets": outs,
        "outlet_count": len(outs),
        "sources": sources[:6],
        "source_text": "\n\n".join(texts),
        "headlines_text": "\n".join(dict.fromkeys(headlines))[:3000],
    }


def find_stories(cfg, history, want=5):
    items, failed = fetch_all(cfg)
    if not items:
        raise RuntimeError("No news could be fetched from any feed")
    by_id = {i["id"]: i for i in items}
    try:
        groups = group_with_gemini(items, cfg, history)
        method = "gemini"
    except Exception as e:  # noqa: BLE001
        log.warning("Gemini grouping failed (%s); using simple grouping", e)
        groups, method = group_simple(items), "simple"

    min_out = cfg.get("min_outlets", 2)
    scored = []
    for order, g in enumerate(groups):
        n = len(outlets_for(g["ids"], by_id))
        if n >= min_out:
            # outlet count drives trending; editor order breaks ties
            scored.append((n, -order, g))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    skipped_single = len(groups) - len(scored)
    stories = [build_story(g, by_id, r + 1) for r, (_, _, g) in enumerate(scored[:want])]
    log.info("Stories: %d chosen (%s grouping), %d single-source skipped", len(stories), method, skipped_single)
    return stories, {"headlines": len(items), "feeds_failed": failed, "grouping": method,
                     "single_source_skipped": skipped_single}
