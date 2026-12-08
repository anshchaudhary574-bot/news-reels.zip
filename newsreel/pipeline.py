"""Morning job, slot job (reminder / auto-post) and setup check."""
import datetime as dt
import json
import os
import gc
import multiprocessing as mp
import shutil
import time
import traceback

from .telegram import Telegram, caption_block, esc, safe_send
from .util import ROOT, env, load_account, log, now_ist, read_json, today_ist, write_json

STATE = ROOT / "state"          # where the workflow puts yesterday's / today's manifest
OUTPUT = ROOT / "output"


def _slot_for(cfg, index):
    for s in cfg["schedule"]:
        if s["video"] == index:
            return s["time"]
    return None


def _label(v):
    return "Roundup (all 5 stories)" if v["kind"] == "roundup" else f"Story #{v['index']}"


def _render_job(args):
    import faulthandler
    import sys
    from .assemble import make_video
    from .util import setup_logging
    setup_logging()  # worker processes start fresh, so logging must be set up again
    video, clips, cfg, date_str, outlets, out_dir, name, seed = args
    log.info("Worker started: %s", name)
    # if this video makes no progress for 8 min, print exactly where the code is stuck
    faulthandler.dump_traceback_later(480, repeat=True, file=sys.stderr)
    try:
        return make_video(video, clips, cfg, date_str, outlets, out_dir, name, seed=seed)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-800:]}
    finally:
        faulthandler.cancel_dump_traceback_later()


# ====================================================================== morning run
def run(account, fixture=None, send=True):
    from . import news, writer
    from .assemble import synth_video
    from .tts import Voice
    cfg = load_account(account)
    started = time.monotonic()
    budget = float(env("NEWSREEL_MAX_MINUTES", "95")) * 60   # stop waiting after this; send what is ready

    def left():
        return budget - (time.monotonic() - started)

    date = today_ist()
    date_str = now_ist().strftime("%-d %b %Y")
    out_dir = OUTPUT / account
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    errors, notes = [], []
    tg = None
    if send:
        try:
            tg = Telegram()
        except Exception as e:  # noqa: BLE001
            log.error("Telegram not ready: %s", e)
            errors.append(f"Telegram not ready: {e}")

    prev = read_json(STATE / "manifest.json", {}) or {}
    history = prev.get("history", [])

    # ---- 1. stories + scripts
    try:
        if fixture:
            fx = json.load(open(fixture, encoding="utf-8"))
            videos = fx["videos"]
            outlets = fx["story_outlets"]
            stories = [{"rank": i + 1, "headline": (videos[0]["scenes"][i + 1].get("headline") or ""),
                        "outlets": o, "sources": []} for i, o in enumerate(outlets)]
            news_info = {"fixture": True}
            for v in videos:
                v.setdefault("flags", [])
        else:
            stories, news_info = news.find_stories(cfg, history, want=5)
            if len(stories) < 3:
                raise RuntimeError(f"Only {len(stories)} multi-source stories found today (need 3+)")
            videos = writer.write_all(stories, cfg)
            outlets = [s["outlets"] for s in stories]
            write_json(out_dir / "scripts.json", {"videos": videos, "story_outlets": outlets})
    except Exception as e:  # noqa: BLE001
        log.exception("Story/script step failed")
        msg = f"❌ <b>{esc(cfg['display_name'])}: no videos today</b>\n{esc(type(e).__name__)}: {esc(str(e)[:500])}"
        if tg:
            safe_send(tg.text, msg)
        write_json(out_dir / "manifest.json", {"date": date, "account": account, "videos": [], "history": history,
                                                "error": str(e)})
        raise

    # slide photos (free-licence Wikipedia/Commons only); never stops the run
    if cfg.get("photos") and not fixture:
        try:
            from . import photos
            got, wanted = photos.attach(videos, out_dir / "photos")
            notes.append(f"Slide photos: {got} of {wanted} slides (free-licence, Wikimedia Commons)")
        except Exception as e:  # noqa: BLE001
            log.warning("Photo step failed: %s", e)
            notes.append(f"Slide photos skipped: {str(e)[:100]}")

    # Instagram allows max 5 hashtags per Reel: 3 about the story + 2 fixed account tags
    base = cfg.get("base_hashtags", [])[:2]
    for v in videos:
        topic = [t for t in (v.get("hashtags") or []) if t.lower() not in {x.lower() for x in base}]
        v["hashtags"] = list(dict.fromkeys(topic[:5 - len(base)] + base))[:5]

    # ---- 2. voice (sequential: network TTS)
    voice = Voice(cfg["voice"])
    log.info("Voice engine: %s", voice.engine.name)
    jobs, ok_videos = [], []
    for v in videos:
        if v.get("error"):
            errors.append(f"{_label(v)}: script failed — {v['error'][:150]}")
            continue
        if left() < 15 * 60:   # keep at least 15 min for making the videos
            errors.append(f"{_label(v)}: skipped — ran out of time before the voice step")
            log.error("Out of time, skipping voice for %s", _label(v))
            continue
        t0 = time.monotonic()
        try:
            clips = synth_video(v, voice)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{_label(v)}: voice failed — {str(e)[:150]}")
            log.error("Voice failed for %s: %s", _label(v), e)
            continue
        log.info("Voice done: %s — %d scenes, %.0fs audio, took %.0fs", _label(v), len(clips),
                 sum(len(c) for c in clips) / 24000, time.monotonic() - t0)
        vo = outlets if v["kind"] == "roundup" else [outlets[v["index"] - 1]]
        name = f"{date}_{account}_{v['index']}_{'roundup' if v['kind'] == 'roundup' else 'story'}"
        jobs.append((v, clips, cfg, date_str, vo, str(out_dir), name, 7 + v["index"]))
        ok_videos.append(v)
    notes += voice.notes
    engine = voice.engine.name
    # free the voice model before making videos (less memory, no voice threads left behind)
    voice.engine = None
    del voice
    gc.collect()

    # ---- 3. render in parallel
    # "spawn" starts each worker clean. The default "fork" copies the voice engine's threads
    # into the workers, which can freeze them with no error message.
    procs = max(1, min(len(jobs), (os.cpu_count() or 2)))
    log.info("Making %d videos with %d workers (%.0f min left)", len(jobs), procs, left() / 60)
    results = []
    pool = mp.get_context("spawn").Pool(procs)
    try:
        pending = [pool.apply_async(_render_job, (j,)) for j in jobs]
        for j, p in zip(jobs, pending):
            try:
                results.append(p.get(timeout=max(1, left())))
            except mp.TimeoutError:
                results.append({"error": "not finished in time (video skipped)"})
                log.error("Video %s not finished in time", j[6])
    finally:
        pool.terminate()
        pool.join()
    for v, r in zip(ok_videos, results):
        if "error" in r:
            errors.append(f"{_label(v)}: render failed — {r['error'][:150]}")
            log.error(r.get("trace", ""))
            v["error"] = r["error"]
        else:
            v.update(r)

    made = [v for v in ok_videos if v.get("file")]
    made.sort(key=lambda v: v["index"])

    # ---- 4. deliver to Telegram
    if tg:
        head = (f"🎬 <b>{esc(cfg['display_name'])} — {esc(date_str)}</b>\n"
                f"{len(made)} videos ready. Each video is followed by its caption — copy &amp; paste into Instagram.")
        if cfg.get("auto_post"):
            head += "\n🤖 Auto-posting is ON — these will be posted at the slot times."
        safe_send(tg.text, head)
        for v in made:
            slot = _slot_for(cfg, v["index"])
            title = esc(v.get("title") or v.get("headline") or "")
            cap = f"<b>{_label(v)}</b> · post at <b>{slot}</b>\n{title}"
            if v.get("flags"):
                cap += "\n⚠️ Check the numbers (see report)"
            v["telegram_file_id"] = safe_send(tg.video, v["file"], cap, v.get("duration"))
            safe_send(tg.text, caption_block(v), html_mode=False)

    # ---- 5. report
    report = build_report(cfg, date_str, stories, made, errors, notes, engine, news_info)
    if tg:
        safe_send(tg.text, report)
    print(report.replace("<b>", "").replace("</b>", ""))

    # ---- 6. manifest (used by slot jobs and tomorrow's run)
    new_hist = (history + [s["headline"] for s in stories])[-40:]
    manifest = {
        "date": date, "account": account, "engine": engine, "history": new_hist,
        "test": bool(fixture),   # test-mode runs are never used for posting or story history
        "videos": [{k: v.get(k) for k in ("index", "kind", "title", "headline", "ig_caption", "hashtags",
                                          "flags", "duration", "telegram_file_id")}
                   | {"file": os.path.basename(v["file"]), "caption_text": caption_block(v),
                      "slot": _slot_for(cfg, v["index"])} for v in made],
        "stories": [{"rank": s["rank"], "headline": s["headline"], "outlets": s["outlets"],
                     "links": [x["url"] for x in s.get("sources", [])[:3]]} for s in stories],
        "errors": errors,
    }
    write_json(out_dir / "manifest.json", manifest)
    if not made:
        raise RuntimeError("No videos were produced")
    return manifest


def build_report(cfg, date_str, stories, made, errors, notes, engine, news_info):
    lines = [f"📋 <b>Daily report — {esc(cfg['display_name'])} — {esc(date_str)}</b>", ""]
    lines.append(f"Videos made: <b>{len(made)}/6</b> · Voice: {engine}")
    if news_info.get("headlines"):
        lines.append(f"Headlines scanned: {news_info['headlines']} · single-source stories skipped: "
                     f"{news_info.get('single_source_skipped', 0)}")
    lines += ["", "<b>Today's stories</b>"]
    for s in stories:
        lines.append(f"{s['rank']}. {esc(s['headline'])}")
        lines.append(f"   Outlets ({len(s['outlets'])}): {esc(', '.join(s['outlets'][:6]))}")
        for x in s.get("sources", [])[:2]:
            if x.get("url"):
                lines.append(f"   🔗 <a href=\"{esc(x['url'])}\">{esc(x['source'] or 'link')}</a>")
    flagged = [v for v in made if v.get("flags")]
    if flagged:
        lines += ["", "⚠️ <b>Check before posting</b> (numbers not found in the source, or neutrality issues) — these are NOT auto-posted:"]
        for v in flagged:
            for f in v["flags"][:4]:
                lines.append(f"• {_label(v)}: {esc(f)}")
    if errors or notes or news_info.get("feeds_failed"):
        lines += ["", "<b>Issues</b>"]
        lines += [f"❌ {esc(e)}" for e in errors]
        lines += [f"ℹ️ {esc(n)}" for n in notes]
        ff = news_info.get("feeds_failed") or []
        if ff:
            lines.append(f"ℹ️ {len(ff)} news feeds could not be read today")
    if not errors:
        lines += ["", "✅ All good."]
    return "\n".join(lines)


# ====================================================================== slot job
def slot_index_from_cron(cfg, cron):
    """Map the cron string that fired (UTC) to the schedule slot it was meant for."""
    m, h = cron.split()[:2]
    utc = dt.datetime(2000, 1, 1, int(h), int(m))
    ist = utc + dt.timedelta(hours=5, minutes=30)
    best = None
    for i, s in enumerate(cfg["schedule"]):
        sh, sm = map(int, s["time"].split(":"))
        diff = ((sh * 60 + sm) - (ist.hour * 60 + ist.minute)) % (24 * 60)
        if diff <= 30 and (best is None or diff < best[0]):
            best = (diff, i)
    return best[1] if best else None


def slot(account, slot_no=None, cron=None):
    cfg = load_account(account)
    if slot_no is None and cron:
        slot_no = slot_index_from_cron(cfg, cron)
    if slot_no is None:
        raise SystemExit(f"Could not work out which slot this is (cron={cron})")
    sched = cfg["schedule"][slot_no]
    tg = Telegram()
    man = read_json(STATE / "manifest.json", {}) or {}
    if man.get("date") != today_ist():
        if slot_no == 0:
            tg.text(f"⚠️ <b>{esc(cfg['display_name'])}</b>: today's videos were not found "
                    f"(last run: {esc(man.get('date', 'none'))}). Check GitHub → Actions.")
        return
    v = next((x for x in man["videos"] if x["index"] == sched["video"]), None)
    if not v:
        tg.text(f"⚠️ {esc(cfg['display_name'])} {sched['time']} slot: video #{sched['video']} was not made today.")
        return

    label = esc(f"{cfg['display_name']} · " + ("Roundup" if v["kind"] == "roundup" else f"Story #{v['index']}"))
    if cfg.get("auto_post") and not v.get("flags"):
        from .instagram import Instagram
        path = STATE / "videos" / v["file"]
        msgs, ig_failed = [], False
        try:
            ig = Instagram(cfg.get("ig_user_id_secret", "IG_USER_ID"), ai_label=bool(cfg.get("ai_label")))
            res = ig.post_reel(str(path), v["caption_text"])
            if res.get("already_posted"):
                msgs.append(f"ℹ️ {label} ({sched['time']}) was already on Instagram — skipped: {esc(res['permalink'])}")
            else:
                msgs.append(f"✅ Posted {label} ({sched['time']}) on Instagram: {esc(res.get('permalink') or res['media_id'])}")
        except Exception as e:  # noqa: BLE001
            ig_failed = True
            msgs.append(f"❌ Instagram auto-post failed for {label} ({sched['time']}): {esc(str(e)[:300])}")
        if cfg.get("fb_page_id"):
            try:
                from .facebook import FacebookPage
                fb = FacebookPage(cfg["fb_page_id"], ai_label=bool(cfg.get("ai_label")))
                res = fb.post_reel(str(path), v["caption_text"])
                if res.get("already_posted"):
                    msgs.append(f"ℹ️ Already on Facebook — skipped: {esc(res['permalink'])}")
                else:
                    msgs.append(f"✅ Posted on Facebook: {esc(res['permalink'])}")
            except Exception as e:  # noqa: BLE001
                msgs.append(f"❌ Facebook post failed: {esc(str(e)[:300])}")
        tg.text("\n".join(msgs))
        if ig_failed:
            tg.text("Please post manually:")
            _remind(tg, v, sched, label)
        return
    if cfg.get("auto_post") and v.get("flags"):
        tg.text(f"⚠️ {label} was NOT auto-posted — it needs checking:\n" +
                "\n".join(f"• {esc(f)}" for f in v["flags"][:4]) + "\nPlease review and post manually.")
    if cfg.get("send_reminders", True) or cfg.get("auto_post"):
        _remind(tg, v, sched, label)


def _remind(tg, v, sched, label):
    cap = f"⏰ <b>{sched['time']} — post now: {label}</b>\n{esc(v.get('title') or v.get('headline') or '')}"
    if v.get("telegram_file_id"):
        tg.video_by_id(v["telegram_file_id"], cap)
    else:
        tg.text(cap)
    tg.text(v["caption_text"], html_mode=False)


# ====================================================================== setup check
def check():
    import requests
    print("Checking setup...\n")
    ok = True
    # Gemini
    try:
        from . import gemini
        r = gemini.generate_json('Return JSON {"ok": true}', temperature=0)
        print(f"✅ Gemini key works (model: {gemini._working_model})" if r else "❌ Gemini: empty reply")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"❌ Gemini: {e}")
    # Azure
    try:
        from .tts import AzureTTS
        a = AzureTTS("hi-IN-MadhurNeural", "+0%").say("नमस्ते, ये एक टेस्ट है।")
        print(f"✅ Azure Speech key works ({len(a) / 24000:.1f}s test audio)")
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ Azure Speech: {e}\n   (videos will use the Kokoro backup voice)")
    # Telegram
    try:
        token = env("TELEGRAM_BOT_TOKEN", required=True)
        from .telegram import API
        me = requests.get(API.format(token=token, method="getMe"), timeout=20).json()
        if not me.get("ok"):
            raise RuntimeError(me.get("description"))
        print(f"✅ Telegram bot: @{me['result']['username']}")
        tg = Telegram()
        print(f"✅ Telegram chat id: {tg.chat_id}   <- save this as secret TELEGRAM_CHAT_ID")
        tg.text("✅ News reel bot connected. Videos will arrive here every morning.")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"❌ Telegram: {e}")
    if not ok:
        raise SystemExit(1)
