"""Offline test of the live-news path: fake feeds + fake Gemini, no rendering.
Run: python -m pytest -q tests/test_offline.py   (or python tests/test_offline.py)"""
import json
import sys
import time
from email.utils import formatdate
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from newsreel import gemini, news, writer  # noqa: E402
from newsreel.util import load_account  # noqa: E402

NOW = formatdate(time.time() - 3600)


def gn_feed(items):
    out = []
    for title, src, related in items:
        rel = "".join(f'<li><a href="https://news.google.com/x">{t}</a>&nbsp;&nbsp;<font color="#6f6f6f">{s}</font></li>'
                      for t, s in related)
        out.append(f"<item><title>{title} - {src}</title><link>https://news.google.com/rss/articles/abc</link>"
                   f"<pubDate>{NOW}</pubDate><description><![CDATA[<ol>{rel}</ol>]]></description>"
                   f'<source url="https://{src.lower()}.com">{src}</source></item>')
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Google News</title>{"".join(out)}</channel></rss>'


def pub_feed(name, items):
    out = "".join(f"<item><title>{t}</title><link>https://{name.lower()}.com/{i}</link><pubDate>{NOW}</pubDate>"
                  f"<description>{d}</description></item>" for i, (t, d) in enumerate(items))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>{name}</title>{out}</channel></rss>'


FEEDS = {
    "gnews": gn_feed([
        ("OpenAI launches local inference for APIs in India", "Mint", [("OpenAI starts India data processing", "Economic Times"), ("OpenAI local inference India", "Moneycontrol")]),
        ("Tata Sons infuses Rs 1,100 crore into Tata Electronics", "Business Standard", [("Tata Electronics gets fresh capital", "DigiTimes")]),
        ("Small blog writes about a rumoured phone", "RandomBlog", []),
        ("Vivo X500 series launches in India on November 26", "Gadgets 360", [("Vivo X500 launch date", "91mobiles"), ("Vivo X500 India price", "India Today")]),
        ("TRAI proposes AI disclosure rules for telecom vendors", "Medianama", [("TRAI draft AI rules", "Telecom Talk")]),
        ("Google Pixel Drop adds Gemini features", "The Verge", [("Pixel November drop", "9to5Google")]),
    ]),
    "feed": pub_feed("TechCrunch", [("OpenAI launches local inference in India", "OpenAI said API data for Indian customers can now be processed in India.")]),
}


def fake_get(url):
    return (FEEDS["gnews"] if "news.google.com" in url else FEEDS["feed"]).encode()


def fake_gemini(prompt, temperature=0.5, max_wait=240):
    if "Group headlines" in prompt:
        # pretend the model grouped by keyword
        lines = [l for l in prompt.splitlines() if l[:1].isdigit()]
        groups = {}
        for l in lines:
            i, title = l.split(". ", 1)
            key = next((k for k in ("OpenAI", "Tata", "rumoured", "Vivo", "TRAI", "Pixel") if k in title), None)
            if key:
                groups.setdefault(key, []).append(int(i))
        return {"groups": [{"ids": v, "headline": k + " story"} for k, v in groups.items()]}
    scene = lambda t, cap, stat=None: {"type": t, "voice": "यह एक टेस्ट वाक्य है।", "caption": cap,  # noqa: E731
                                       "highlight": ["test"], "icon": "chip", "stat": stat}
    if "TOP 5" in prompt:
        return {"title": "Aaj ki Top 5", "scenes": [scene("hook", "Aaj ki top 5 test news")] +
                [dict(scene("story", f"Story {i} test caption"), headline=f"H{i}") for i in range(1, 6)] +
                [scene("outro", "Follow karo test")], "ig_caption": "cap", "hashtags": ["AI", "#Tech"]}
    return {"title": "Single", "scenes": [scene("hook", "Big test hook"),
                                          scene("point", "Reports ke mutabik ₹1,100 crore test", {"value": "₹1,100 Cr", "label": "x"}),
                                          scene("point", "Made up 999 number test", {"value": "999", "label": "y"}),
                                          scene("why", "Why test"), scene("question", "Question test?")],
            "ig_caption": "cap", "hashtags": ["#a"]}


def test_pipeline_offline():
    news._get = fake_get
    news.fetch_article_text = lambda url, limit=4000: ""
    gemini.generate_json = fake_gemini
    writer.gemini.generate_json = fake_gemini
    writer.time.sleep = lambda s: None
    cfg = load_account("ai_tech")
    stories, info = news.find_stories(cfg, history=[], want=5)
    heads = [s["headline"] for s in stories]
    print(json.dumps({"heads": heads, "counts": [s["outlet_count"] for s in stories], "info": {k: v for k, v in info.items() if k != "feeds_failed"}}, indent=1))
    assert "rumoured story" not in heads, "single-source story must be skipped"
    assert len(stories) == 5
    assert stories[0]["outlet_count"] >= stories[-1]["outlet_count"]
    vids = writer.write_all(stories, cfg)
    assert len(vids) == 6 and vids[0]["kind"] == "roundup"
    flags = [f for v in vids for f in v.get("flags", [])]
    print("flags:", flags[:4])
    assert any("999" in f for f in flags), "made-up number must be flagged"
    tata = next(v for v in vids[1:] if v["headline"] == "Tata story")
    assert not any("1100" in f for f in tata["flags"]), "number present in source must not be flagged"
    assert vids[0]["hashtags"][0] == "#AI"


def test_simple_grouping():
    items = [{"id": 0, "title": "OpenAI launches local inference for APIs in India", "source": "A", "related": []},
             {"id": 1, "title": "OpenAI local inference APIs India launch", "source": "B", "related": []},
             {"id": 2, "title": "Vivo X500 phone launches", "source": "C", "related": []}]
    g = news.group_simple(items)
    assert len(g) == 2, g


if __name__ == "__main__":
    test_simple_grouping()
    test_pipeline_offline()
    print("ALL OFFLINE TESTS PASSED")
