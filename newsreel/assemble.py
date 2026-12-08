"""Turn a script into a finished MP4: voice per scene -> timeline -> audio mix -> frames."""
import re
from pathlib import Path

import soundfile as sf

from . import audio, render
from .util import log

LEAD = 0.20      # silence before first line
GAP = 0.18       # pause between scenes (snappier reel pace)
TAIL = 0.9       # ending hold


def chunk_caption(caption, t0, t1, max_words=5, max_chars=30):
    words = caption.split()
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            chunks.append(" ".join(cur))
            cur = []
        cur.append(w)
        if re.search(r"[.!?,;:]$", w) and len(cur) >= 3:
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        chunks.append(" ".join(cur))
    total = sum(len(c) + 4 for c in chunks) or 1
    out, t = [], t0
    for c in chunks:
        d = (t1 - t0) * (len(c) + 4) / total
        out.append({"t0": t, "t1": t + d, "text": c})
        t += d
    if out:
        out[-1]["t1"] = t1 + GAP * 0.8  # keep last words on screen through the pause
    return out


def synth_video(video, voice):
    """Synthesise every scene; if the engine changes midway, redo the whole video for one consistent voice."""
    engine_before = voice.engine.name
    clips = []
    for i, sc in enumerate(video["scenes"], 1):
        log.info("  voice %s video %s scene %d/%d (%d words)", engine_before, video.get("index"), i,
                 len(video["scenes"]), len(sc["voice"].split()))
        clips.append(voice.say(sc["voice"]))
    if voice.engine.name != engine_before:
        clips = [voice.say(sc["voice"]) for sc in video["scenes"]]
    return clips


_LATIN = re.compile(r"[^\x20-\x7E\u00C0-\u017F]")


def _clean_outlets(outs):
    out = []
    for o in outs or []:
        c = re.sub(r"\s{2,}", " ", _LATIN.sub("", str(o))).strip(" -|,")
        if len(c) >= 2:
            out.append(c)
    return out


def build_spec(video, clips, cfg, date_str, story_outlets):
    scenes, voice_at, t = [], [], LEAD
    transitions = []
    story_no = 0
    for i, (sc, clip) in enumerate(zip(video["scenes"], clips)):
        dur = len(clip) / 24000
        start = 0.0 if i == 0 else t
        v0 = t
        end = v0 + dur + GAP
        if sc["type"] == "story":
            story_no += 1
        outs = []
        if video["kind"] == "single":
            outs = story_outlets[0]
        elif sc["type"] == "story" and story_no <= len(story_outlets):
            outs = story_outlets[story_no - 1]
        scenes.append({**sc, "start": start, "end": end, "story_no": story_no if sc["type"] == "story" else 0,
                       "chunks": chunk_caption(sc["caption"], v0, v0 + dur),
                       "sources_text": ("Source: " + ", ".join(_clean_outlets(outs)[:4])) if _clean_outlets(outs) else ""})
        voice_at.append((v0, clip))
        if i > 0:
            transitions.append(start)
        t = end
    total = t + TAIL
    scenes[-1]["end"] = total + 1
    spec = {"kind": video["kind"], "title": video.get("title", ""), "total": total, "scenes": scenes,
            "theme": cfg["theme"], "handle": cfg["handle"], "tagline": cfg["tagline"], "date": date_str}
    return spec, voice_at, transitions


def make_video(video, clips, cfg, date_str, story_outlets, out_dir, name, seed=7):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spec, voice_at, trans = build_spec(video, clips, cfg, date_str, story_outlets)
    mix = audio.mix(voice_at, spec["total"], trans, seed=seed)
    wav = out_dir / f"{name}.wav"
    sf.write(wav, mix, audio.SR)
    mp4 = out_dir / f"{name}.mp4"
    thumb = out_dir / f"{name}_preview.png"
    render.render(spec, wav, mp4, preview_png=thumb)
    wav.unlink(missing_ok=True)
    log.info("Rendered %s (%.1fs)", mp4.name, spec["total"])
    return {"file": str(mp4), "preview": str(thumb), "duration": round(spec["total"], 1)}
