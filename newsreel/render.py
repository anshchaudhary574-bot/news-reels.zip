"""Draw every frame of a 9:16 reel with cairo and pipe it to FFmpeg."""
import math
import re
import subprocess

import cairo
import numpy as np

from .icons import draw_icon
from .util import hex_rgb

W, H = 1080, 1920
FPS = 30
F_HEAVY = "Poppins ExtraBold"
F_BOLD = "Poppins"          # used with BOLD weight
F_SEMI = "Poppins SemiBold"
F_CAP = "Inter SemiBold"
F_CAP_B = "Inter"           # with BOLD weight

# layout (keeps text out of Instagram's UI zones: top ~220px, bottom ~380px, right ~140px)
PROG_Y = 236
VIS_TOP, VIS_BOT = 300, 1210
CAP_CY = 1375
SRC_Y = 1530
SAFE_L, SAFE_R = 70, W - 130


# ------------------------------------------------------------------ helpers
def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def ease_back(x):
    x = max(0.0, min(1.0, x))
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def font(cr, family, size, bold=False):
    cr.select_font_face(family, cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)


def text_w(cr, s):
    return cr.text_extents(s).x_advance


def wrap(cr, text, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_w(cr, t) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(cr, text, family, max_w, size, min_size, max_lines, bold=False):
    s = size
    while s >= min_size:
        font(cr, family, s, bold)
        lines = wrap(cr, text, max_w)
        if len(lines) <= max_lines and all(text_w(cr, l) <= max_w for l in lines):
            return s, lines
        s -= 4
    font(cr, family, min_size, bold)
    lines = wrap(cr, text, max_w)[:max_lines]
    return min_size, lines


def norm(w):
    return re.sub(r"[^\w₹$%.]", "", w.lower())


# ------------------------------------------------------------------ renderer
class Reel:
    def __init__(self, spec):
        self.s = spec
        th = spec["theme"]
        self.c = {k: hex_rgb(v) for k, v in th.items()}
        self.bg = self._make_bg()
        rng = np.random.default_rng(42)
        self.parts = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(1.5, 4.5), rng.uniform(12, 40),
                       rng.uniform(0, 6.28)) for _ in range(46)]
        self._photos = {}
        self._photo_on = False

    def _make_bg(self):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        cr = cairo.Context(surf)
        g = cairo.LinearGradient(0, 0, 0, H)
        g.add_color_stop_rgb(0, *self.c["bg_top"])
        g.add_color_stop_rgb(1, *self.c["bg_bottom"])
        cr.set_source(g)
        cr.paint()
        v = cairo.RadialGradient(W / 2, H / 2, H * 0.2, W / 2, H / 2, H * 0.75)
        v.add_color_stop_rgba(0, 0, 0, 0, 0)
        v.add_color_stop_rgba(1, 0, 0, 0, 0.55)
        cr.set_source(v)
        cr.paint()
        return surf

    # ---------------- background layers
    def background(self, cr, t):
        cr.set_source_surface(self.bg, 0, 0)
        cr.paint()
        # glow blob
        pulse = 0.5 + 0.5 * math.sin(t * 1.3)
        g = cairo.RadialGradient(W / 2, 700, 10, W / 2, 700, 620)
        g.add_color_stop_rgba(0, *self.c["primary"], 0.16 + 0.05 * pulse)
        g.add_color_stop_rgba(1, *self.c["primary"], 0)
        cr.set_source(g)
        cr.paint()
        # moving grid
        cr.set_line_width(1.2)
        cr.set_source_rgba(*self.c["grid"], 0.06)
        off = (t * 22) % 90
        for y in np.arange(-90 + off, H, 90):
            cr.move_to(0, y); cr.line_to(W, y)
        for x in range(0, W + 1, 90):
            cr.move_to(x, 0); cr.line_to(x, H)
        cr.stroke()
        # particles
        for (x, y, r, sp, ph) in self.parts:
            yy = (y - t * sp) % H
            a = 0.25 + 0.25 * math.sin(t * 1.7 + ph)
            cr.set_source_rgba(*self.c["primary"], a)
            cr.arc(x + 10 * math.sin(t * 0.5 + ph), yy, r, 0, 2 * math.pi)
            cr.fill()

    # ---------------- full-screen slide photo (politics): photo -> dark overlay -> credit
    def _photo(self, path):
        if path not in self._photos:
            try:
                self._photos[path] = cairo.ImageSurface.create_from_png(path)
            except Exception:  # noqa: BLE001
                self._photos[path] = None
        return self._photos[path]

    def photo_layer(self, cr, t, sc):
        img = self._photo(sc["photo_path"]) if sc.get("photo_path") else None
        self._photo_on = img is not None
        if not img:
            return
        local = t - sc["start"]
        a = ease_out(local / 0.45) * max(0.0, min(1.0, (sc["end"] - t) / 0.22))
        if a <= 0.01:
            return
        z = 1.0 + 0.06 * min(1.0, local / max(1.0, sc["end"] - sc["start"]))   # slow zoom
        cr.save()
        cr.translate(W / 2, H / 2); cr.scale(z, z); cr.translate(-W / 2, -H / 2)
        cr.set_source_surface(img, 0, 0)
        cr.paint_with_alpha(a)
        cr.restore()
        g = cairo.LinearGradient(0, 0, 0, H)
        for pos, key, al in ((0, "bg_top", 0.78), (0.17, "bg_top", 0.40), (0.34, "bg_top", 0.28),
                             (0.48, "bg_bottom", 0.62), (0.66, "bg_bottom", 0.86), (1, "bg_bottom", 0.94)):
            g.add_color_stop_rgba(pos, *self.c[key], al)
        cr.set_source(g)
        cr.paint_with_alpha(a)
        credit = sc.get("photo_credit") or ""
        if credit:
            size = 21
            font(cr, F_SEMI, size)
            while size > 15 and text_w(cr, credit) > W - 2 * SAFE_L:
                size -= 1
                font(cr, F_SEMI, size)
            cr.set_source_rgba(*self.c["text"], 0.7 * a)
            cr.move_to(SAFE_L, PROG_Y + 46); cr.show_text(credit)

    # ---------------- header + progress
    def header(self, cr, t):
        s = self.s
        font(cr, F_SEMI, 34)
        hw = text_w(cr, s["handle"])
        x, y = SAFE_L, 118
        cr.set_source_rgba(*self.c["card"], 0.85)
        rrect(cr, x, y - 46, hw + 86, 66, 33); cr.fill()
        cr.set_source_rgb(*self.c["primary"])
        cr.set_line_width(2.5)
        rrect(cr, x, y - 46, hw + 86, 66, 33); cr.stroke()
        dot = 0.55 + 0.45 * math.sin(t * 5)
        cr.set_source_rgba(*self.c["accent"], dot)
        cr.arc(x + 34, y - 13, 9, 0, 2 * math.pi); cr.fill()
        cr.set_source_rgb(*self.c["text"])
        cr.move_to(x + 56, y); cr.show_text(s["handle"])
        font(cr, F_HEAVY, 30)
        tag = s["tagline"]
        tw = text_w(cr, tag)
        cr.set_source_rgb(*self.c["primary"])
        cr.move_to(W - SAFE_L - tw, y - 20); cr.show_text(tag)
        font(cr, F_SEMI, 26)
        dw = text_w(cr, s["date"])
        cr.set_source_rgb(*self.c["muted"])
        cr.move_to(W - SAFE_L - dw, y + 16); cr.show_text(s["date"])

    def progress(self, cr, t, sc):
        s = self.s
        x0, x1 = SAFE_L, W - SAFE_L
        if s["kind"] == "roundup":
            n = 5
            gap = 14
            w = (x1 - x0 - gap * (n - 1)) / n
            for i in range(n):
                x = x0 + i * (w + gap)
                cr.set_source_rgba(*self.c["text"], 0.18)
                rrect(cr, x, PROG_Y, w, 10, 5); cr.fill()
                no = sc.get("story_no") or 0
                if sc["type"] == "outro" or i + 1 < no:
                    f = 1
                elif i + 1 == no:
                    f = (t - sc["start"]) / max(0.1, sc["end"] - sc["start"])
                else:
                    f = 0
                if f > 0:
                    cr.set_source_rgb(*(self.c["accent"] if i + 1 == no else self.c["primary"]))
                    rrect(cr, x, PROG_Y, max(10, w * min(1, f)), 10, 5); cr.fill()
        else:
            cr.set_source_rgba(*self.c["text"], 0.18)
            rrect(cr, x0, PROG_Y, x1 - x0, 10, 5); cr.fill()
            cr.set_source_rgb(*self.c["primary"])
            rrect(cr, x0, PROG_Y, max(10, (x1 - x0) * min(1, t / s["total"])), 10, 5); cr.fill()

    # ---------------- reusable pieces
    def chip(self, cr, text, cx, y, a, color=None, dark_text=True, size=34):
        font(cr, F_HEAVY, size)
        tw = text_w(cr, text)
        w, h = tw + 64, size + 34
        cr.save()
        cr.translate(cx, y + h / 2)
        sc = 0.6 + 0.4 * ease_back(a)
        cr.scale(sc, sc)
        cr.set_source_rgba(*(color or self.c["accent"]), min(1, a * 1.5))
        rrect(cr, -w / 2, -h / 2, w, h, h / 2); cr.fill()
        cr.set_source_rgba(*((0.05, 0.06, 0.12) if dark_text else self.c["text"]), min(1, a * 1.5))
        cr.move_to(-tw / 2, size * 0.36); cr.show_text(text)
        cr.restore()

    def pills(self, cr, words, y, a):
        font(cr, F_HEAVY, 40)
        items = [w.upper() for w in words][:3]
        ws = [text_w(cr, w) + 60 for w in items]
        x = SAFE_L
        for i, (w, pw) in enumerate(zip(items, ws)):
            k = ease_out((a - i * 0.15) * 1.5)
            if k <= 0 or x + pw > SAFE_R + 40:
                continue
            cr.set_source_rgba(*self.c["primary"], 0.14 * k)
            rrect(cr, x, y, pw, 76, 38); cr.fill()
            cr.set_source_rgba(*self.c["primary"], k)
            cr.set_line_width(3)
            rrect(cr, x, y, pw, 76, 38); cr.stroke()
            cr.move_to(x + 30, y + 52); cr.show_text(w)
            x += pw + 18

    def icon_disc(self, cr, name, cx, cy, r, a, t, color=None):
        if self._photo_on:          # the photo replaces the icon on this slide
            return
        k = ease_back(a)
        if k < 0.02:
            return
        cr.save()
        cr.translate(cx, cy)
        cr.scale(k, k)
        g = cairo.RadialGradient(0, 0, r * 0.6, 0, 0, r * 1.7)
        g.add_color_stop_rgba(0, *self.c["primary"], 0.35)
        g.add_color_stop_rgba(1, *self.c["primary"], 0)
        cr.set_source(g)
        cr.arc(0, 0, r * 1.7, 0, 2 * math.pi); cr.fill()
        cr.set_source_rgb(*self.c["card"])
        cr.arc(0, 0, r, 0, 2 * math.pi); cr.fill()
        cr.set_line_width(5)
        cr.set_source_rgb(*(color or self.c["primary"]))
        cr.arc(0, 0, r, 0, 2 * math.pi); cr.stroke()
        # rotating arc accent
        cr.set_source_rgb(*self.c["accent"])
        cr.set_line_width(6)
        st = t * 1.6
        cr.arc(0, 0, r + 16, st, st + 1.1); cr.stroke()
        draw_icon(cr, name, r * 1.05, color or self.c["primary"], t)
        cr.restore()

    def lines_center(self, cr, lines, size, family, y, color, a, highlight=(), bold=False, hl_color=None):
        """Draw centred lines word by word (for highlight colours). y = baseline of first line."""
        hl = {norm(x) for h in highlight for x in h.split()} if highlight else set()
        lh = size * 1.12
        for i, line in enumerate(lines):
            la = ease_out((a - i * 0.12) * 1.6)
            if la <= 0:
                continue
            font(cr, family, size, bold)
            lw = text_w(cr, line)
            x = W / 2 - lw / 2
            yy = y + i * lh + (1 - la) * 40
            for w in line.split(" "):
                col = (hl_color or self.c["accent"]) if norm(w) in hl else color
                cr.set_source_rgba(*col, la)
                cr.move_to(x, yy); cr.show_text(w)
                x += text_w(cr, w + " ")
        return y + len(lines) * lh

    def stat_block(self, cr, stat, cy, a, t0_local):
        value = stat["value"]
        m = re.search(r"\d[\d,]*(?:\.\d+)?", value)
        shown = value
        if m:
            raw = m.group(0)
            num = float(raw.replace(",", ""))
            k = ease_out(t0_local / 0.9)
            cur = num * k
            dec = len(raw.split(".")[1]) if "." in raw else 0
            if "," in raw:
                # Indian/intl grouping as in source
                s = f"{cur:,.{dec}f}"
            else:
                s = f"{cur:.{dec}f}"
            shown = value[: m.start()] + s + value[m.end():]
        size, lines = fit(cr, value, F_HEAVY, SAFE_R - SAFE_L - 40, 170, 80, 1)
        font(cr, F_HEAVY, size)
        tw = text_w(cr, value)
        cw = min(SAFE_R - SAFE_L + 60, max(tw + 110, 560))
        ch = size + 150
        cr.set_source_rgba(*self.c["card"], 0.75 * ease_out(a))
        rrect(cr, W / 2 - cw / 2, cy - ch / 2, cw, ch, 36); cr.fill()
        cr.set_source_rgba(*self.c["primary"], 0.9 * ease_out(a))
        cr.set_line_width(3)
        rrect(cr, W / 2 - cw / 2, cy - ch / 2, cw, ch, 36); cr.stroke()
        sc = 0.8 + 0.2 * ease_out(a)
        cr.save()
        cr.translate(W / 2, cy + size * 0.12)
        cr.scale(sc, sc)
        cr.set_source_rgba(*self.c["primary"], ease_out(a))
        cr.move_to(-tw / 2, 0); cr.show_text(shown)
        cr.restore()
        label = (stat.get("label") or "").upper()
        if label:
            font(cr, F_SEMI, 40)
            lw = text_w(cr, label)
            cr.set_source_rgba(*self.c["muted"], ease_out(a))
            cr.move_to(W / 2 - lw / 2, cy + ch / 2 - 30); cr.show_text(label)

    # ---------------- scene visuals
    def scene(self, cr, t, sc):
        local = t - sc["start"]
        a = local / 0.5
        out = min(1.0, (sc["end"] - t) / 0.22)
        cr.push_group()
        getattr(self, "v_" + sc["type"], self.v_point)(cr, t, sc, local, a)
        cr.pop_group_to_source()
        cr.paint_with_alpha(max(0.0, min(1.0, out)))

    def v_hook(self, cr, t, sc, local, a):
        kind = self.s["kind"]
        self.chip(cr, "AAJ KI TOP 5" if kind == "roundup" else "BREAKING", W / 2, 390, a)
        self.icon_disc(cr, sc["icon"], W / 2, 660, 135, (local - 0.1) / 0.5, t)
        title = self.s["title"] or sc["caption"]
        size, lines = fit(cr, title, F_HEAVY, SAFE_R - SAFE_L, 104, 64, 3)
        self.lines_center(cr, lines, size, F_HEAVY, 960, self.c["text"], (local - 0.25) / 0.5,
                          highlight=title.split()[-1:], hl_color=self.c["primary"])

    def v_story(self, cr, t, sc, local, a):
        no = sc.get("story_no", 1)
        k = ease_out(a)
        cr.save()
        font(cr, F_HEAVY, 230)
        cr.move_to(SAFE_L - 200 * (1 - k), 590)
        cr.text_path(f"{no:02d}")
        cr.set_source_rgba(*self.c["accent"], k)
        cr.set_line_width(4)
        cr.stroke()
        cr.restore()
        font(cr, F_SEMI, 34)
        cr.set_source_rgba(*self.c["muted"], k)
        cr.move_to(SAFE_L + 8, 655); cr.show_text(f"STORY {no}/5")
        self.icon_disc(cr, sc["icon"], 790, 470, 100, (local - 0.1) / 0.5, t)
        head = sc.get("headline") or sc["caption"]
        size, lines = fit(cr, head, F_HEAVY, SAFE_R - SAFE_L, 84, 56, 3)
        lh = size * 1.12
        y = 790
        for i, line in enumerate(lines):
            la = ease_out((a - 0.25 - i * 0.12) * 1.6)
            font(cr, F_HEAVY, size)
            cr.set_source_rgba(*self.c["text"], la)
            cr.move_to(SAFE_L + (1 - la) * 60, y + i * lh); cr.show_text(line)
        if sc.get("stat"):
            self.stat_block(cr, sc["stat"], 1110, (local - 0.6) / 0.5, max(0, local - 0.6))
        elif sc["highlight"]:
            self.pills(cr, sc["highlight"], y + len(lines) * lh + 40, (local - 0.6) / 0.5)

    def v_point(self, cr, t, sc, local, a):
        label = {"why": "WHY IT MATTERS", "point": "KEY FACT"}.get(sc["type"], "KEY FACT")
        self.chip(cr, label, W / 2, 360, a, color=self.c["accent"] if sc["type"] == "why" else self.c["primary"])
        if sc.get("stat"):
            self.icon_disc(cr, sc["icon"], W / 2, 590, 95, (local - 0.1) / 0.5, t)
            self.stat_block(cr, sc["stat"], 930, (local - 0.3) / 0.5, max(0, local - 0.3))
        else:
            self.icon_disc(cr, sc["icon"], W / 2, 660, 140, (local - 0.1) / 0.5, t)
            words = sc["highlight"] or sc["caption"].split()[:4]
            text = " • ".join(words) if sc["highlight"] else " ".join(words)
            size, lines = fit(cr, text.upper(), F_HEAVY, SAFE_R - SAFE_L, 96, 60, 3)
            self.lines_center(cr, lines, size, F_HEAVY, 980, self.c["primary"], (local - 0.3) / 0.5)

    v_why = v_point

    def v_question(self, cr, t, sc, local, a):
        pulse = 1 + 0.05 * math.sin(local * 5)
        cr.save()
        cr.translate(W / 2, 620)
        cr.scale(pulse, pulse)
        cr.translate(-W / 2, -620)
        self.icon_disc(cr, "question", W / 2, 620, 150, a, t, color=self.c["accent"])
        cr.restore()
        self.lines_center(cr, ["AAPKI RAAY?"], 104, F_HEAVY, 940, self.c["text"], (local - 0.2) / 0.5)
        self.chip(cr, "COMMENT KARO", W / 2, 1030, (local - 0.4) / 0.5, color=self.c["primary"])
        # bouncing arrow
        k = ease_out((local - 0.6) / 0.4)
        if k > 0:
            y = 1160 + 14 * math.sin(local * 6)
            cr.set_source_rgba(*self.c["primary"], k)
            cr.set_line_width(9)
            cr.move_to(W / 2 - 36, y); cr.line_to(W / 2, y + 36); cr.line_to(W / 2 + 36, y)
            cr.stroke()

    def v_outro(self, cr, t, sc, local, a):
        self.icon_disc(cr, "bell", W / 2, 630, 135, a, t, color=self.c["accent"])
        self.lines_center(cr, ["FOLLOW KARO"], 100, F_HEAVY, 940, self.c["text"], (local - 0.2) / 0.5)
        font(cr, F_HEAVY, 64)
        hw = text_w(cr, self.s["handle"])
        k = ease_out((local - 0.4) / 0.5)
        cr.set_source_rgba(*self.c["primary"], k)
        cr.move_to(W / 2 - hw / 2, 1050); cr.show_text(self.s["handle"])
        self.chip(cr, "DAILY " + self.s["tagline"], W / 2, 1110, (local - 0.6) / 0.5, size=30)

    # ---------------- captions + sources
    def caption(self, cr, t, sc):
        ch = None
        for c in sc["chunks"]:
            if c["t0"] <= t < c["t1"]:
                ch = c
                break
        if ch is None:
            return
        k = ease_out((t - ch["t0"]) / 0.12)
        size, lines = fit(cr, ch["text"], F_CAP, SAFE_R - SAFE_L - 60, 60, 44, 2)
        font(cr, F_CAP, size)
        bw = max(text_w(cr, l) for l in lines) + 70
        bh = len(lines) * size * 1.22 + 46
        top = CAP_CY - bh / 2
        cr.save()
        cr.translate(W / 2, CAP_CY)
        s = 0.92 + 0.08 * k
        cr.scale(s, s)
        cr.translate(-W / 2, -CAP_CY)
        cr.set_source_rgba(0.02, 0.03, 0.08, 0.72 * k)
        rrect(cr, W / 2 - bw / 2, top, bw, bh, 26); cr.fill()
        hl = {norm(x) for h in sc["highlight"] for x in h.split()}
        for i, line in enumerate(lines):
            lw = text_w(cr, line)
            x = W / 2 - lw / 2
            y = top + 23 + size * 0.95 + i * size * 1.22
            for w in line.split(" "):
                col = self.c["accent"] if norm(w) in hl else self.c["text"]
                cr.set_source_rgba(*col, k)
                cr.move_to(x, y); cr.show_text(w)
                x += text_w(cr, w + " ")
        cr.restore()

    def sources(self, cr, sc):
        txt = sc.get("sources_text")
        if not txt:
            return
        font(cr, F_SEMI, 27)
        s, lines = fit(cr, txt, F_SEMI, SAFE_R - SAFE_L, 27, 22, 1)
        cr.set_source_rgba(*self.c["muted"], 0.9)
        lw = text_w(cr, lines[0])
        cr.move_to(W / 2 - lw / 2, SRC_Y); cr.show_text(lines[0])

    # ---------------- frame
    def frame(self, cr, t):
        sc = self.s["scenes"][-1]
        for x in self.s["scenes"]:
            if x["start"] <= t < x["end"]:
                sc = x
                break
        self.background(cr, t)
        self.photo_layer(cr, t, sc)
        self.header(cr, t)
        self.progress(cr, t, sc)
        self.scene(cr, t, sc)
        self.caption(cr, t, sc)
        self.sources(cr, sc)


def render(spec, audio_wav, out_mp4, fps=FPS, preview_png=None):
    import logging
    import os
    import time
    rlog = logging.getLogger("newsreel")
    name = os.path.basename(str(out_mp4))
    reel = Reel(spec)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(surf)
    n = int(math.ceil(spec["total"] * fps))
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
           "-i", str(audio_wav),
           "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-g", "60", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-shortest", str(out_mp4)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    rlog.info("Drawing %s: %d frames", name, n)
    t_start = time.monotonic()
    marks = {int(n * k / 4): k * 25 for k in (1, 2, 3)}
    try:
        for i in range(n):
            if i in marks:
                el = time.monotonic() - t_start
                rlog.info("  %s %d%% (%.0f frames/s)", name, marks[i], i / max(el, 0.01))
            t = i / fps
            reel.frame(cr, t)
            surf.flush()
            p.stdin.write(surf.get_data())
            if preview_png and i == int(n * 0.5):
                surf.write_to_png(preview_png)
    finally:
        p.stdin.close()
        p.wait()
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {out_mp4}")


def snapshot(spec, t, png):
    reel = Reel(spec)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(surf)
    reel.frame(cr, t)
    surf.write_to_png(png)
