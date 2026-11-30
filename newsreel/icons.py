"""Simple line icons drawn with cairo. Each draws inside a box of size s centred at (0,0)."""
import math

ICON_NAMES = ["chip", "robot", "globe", "rupee", "dollar", "chart", "building", "phone", "rocket",
              "shield", "cloud", "bulb", "question", "spark", "laptop", "users", "bell", "law", "car"]


def _rr(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def draw_icon(cr, name, s, color, t=0.0):
    """t = time in seconds, for small idle animation."""
    cr.save()
    cr.set_source_rgb(*color)
    cr.set_line_width(max(3, s * 0.06))
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    h = s / 2
    fn = globals().get("_i_" + name, _i_spark)
    fn(cr, s, h, t)
    cr.restore()


def _i_chip(cr, s, h, t):
    _rr(cr, -h * .55, -h * .55, h * 1.1, h * 1.1, h * .12); cr.stroke()
    _rr(cr, -h * .25, -h * .25, h * .5, h * .5, h * .06); cr.fill()
    for k in range(-2, 3):
        o = k * h * .22
        for a, b, c, d in ((o, -h * .55, o, -h * .85), (o, h * .55, o, h * .85),
                           (-h * .55, o, -h * .85, o), (h * .55, o, h * .85, o)):
            cr.move_to(a, b); cr.line_to(c, d)
    cr.stroke()


def _i_robot(cr, s, h, t):
    _rr(cr, -h * .7, -h * .45, h * 1.4, h * 1.05, h * .25); cr.stroke()
    blink = 0.15 if (t % 3.0) < 0.12 else 1.0
    for x in (-h * .3, h * .3):
        cr.save(); cr.translate(x, h * .02); cr.scale(1, blink)
        cr.arc(0, 0, h * .13, 0, 2 * math.pi); cr.restore(); cr.fill()
    cr.move_to(-h * .25, h * .35); cr.line_to(h * .25, h * .35); cr.stroke()
    cr.move_to(0, -h * .45); cr.line_to(0, -h * .75); cr.stroke()
    cr.arc(0, -h * .82, h * .09, 0, 2 * math.pi); cr.fill()
    cr.move_to(-h * .7, h * .1); cr.line_to(-h * .9, h * .1)
    cr.move_to(h * .7, h * .1); cr.line_to(h * .9, h * .1); cr.stroke()


def _i_globe(cr, s, h, t):
    r = h * .8
    cr.arc(0, 0, r, 0, 2 * math.pi); cr.stroke()
    ph = (t * 0.6) % 1.0
    for k in (0, 0.5):
        w = abs(math.cos((ph + k) * math.pi)) * r
        cr.save(); cr.scale(max(w, 1) / r, 1); cr.arc(0, 0, r, 0, 2 * math.pi); cr.restore(); cr.stroke()
    for y in (-r * .45, 0, r * .45):
        w = math.sqrt(r * r - y * y)
        cr.move_to(-w, y); cr.line_to(w, y)
    cr.stroke()


def _i_rupee(cr, s, h, t):
    cr.move_to(-h * .5, -h * .7); cr.line_to(h * .5, -h * .7)
    cr.move_to(-h * .5, -h * .35); cr.line_to(h * .5, -h * .35)
    cr.move_to(-h * .5, -h * .7)
    cr.curve_to(h * .55, -h * .75, h * .55, h * .05, -h * .5, h * .02)
    cr.line_to(h * .35, h * .8)
    cr.stroke()


def _i_dollar(cr, s, h, t):
    cr.move_to(h * .45, -h * .45)
    cr.curve_to(h * .2, -h * .75, -h * .55, -h * .7, -h * .45, -h * .25)
    cr.curve_to(-h * .35, h * .1, h * .5, -h * .05, h * .45, h * .35)
    cr.curve_to(h * .4, h * .75, -h * .3, h * .75, -h * .5, h * .45)
    cr.move_to(0, -h * .9); cr.line_to(0, h * .9)
    cr.stroke()


def _i_chart(cr, s, h, t):
    cr.move_to(-h * .8, -h * .8); cr.line_to(-h * .8, h * .8); cr.line_to(h * .8, h * .8); cr.stroke()
    grow = min(1, 0.5 + (t % 4) / 2)
    for i, v in enumerate((.35, .6, .5, .95)):
        x = -h * .55 + i * h * .38
        hh = h * 1.35 * v * grow
        cr.rectangle(x, h * .7 - hh, h * .24, hh); cr.fill()


def _i_building(cr, s, h, t):
    cr.rectangle(-h * .6, -h * .8, h * .75, h * 1.6); cr.stroke()
    cr.rectangle(h * .15, -h * .2, h * .5, h); cr.stroke()
    for r in range(4):
        for c in range(2):
            cr.rectangle(-h * .45 + c * h * .3, -h * .62 + r * h * .35, h * .14, h * .16)
    cr.fill()


def _i_phone(cr, s, h, t):
    _rr(cr, -h * .45, -h * .85, h * .9, h * 1.7, h * .15); cr.stroke()
    cr.move_to(-h * .12, -h * .68); cr.line_to(h * .12, -h * .68); cr.stroke()
    cr.arc(0, h * .62, h * .07, 0, 2 * math.pi); cr.fill()


def _i_rocket(cr, s, h, t):
    bob = math.sin(t * 4) * h * .04
    cr.translate(0, bob)
    cr.move_to(0, -h * .9)
    cr.curve_to(h * .45, -h * .5, h * .35, h * .3, h * .25, h * .45)
    cr.line_to(-h * .25, h * .45)
    cr.curve_to(-h * .35, h * .3, -h * .45, -h * .5, 0, -h * .9)
    cr.close_path(); cr.stroke()
    cr.arc(0, -h * .25, h * .14, 0, 2 * math.pi); cr.stroke()
    cr.move_to(-h * .3, h * .1); cr.line_to(-h * .55, h * .5); cr.line_to(-h * .25, h * .45)
    cr.move_to(h * .3, h * .1); cr.line_to(h * .55, h * .5); cr.line_to(h * .25, h * .45); cr.stroke()
    fl = 0.6 + 0.4 * abs(math.sin(t * 9))
    cr.move_to(-h * .15, h * .52); cr.line_to(0, h * (.55 + .35 * fl)); cr.line_to(h * .15, h * .52); cr.fill()


def _i_shield(cr, s, h, t):
    cr.move_to(0, -h * .85)
    cr.line_to(h * .7, -h * .55)
    cr.curve_to(h * .7, h * .2, h * .4, h * .6, 0, h * .88)
    cr.curve_to(-h * .4, h * .6, -h * .7, h * .2, -h * .7, -h * .55)
    cr.close_path(); cr.stroke()
    cr.move_to(-h * .3, 0); cr.line_to(-h * .05, h * .25); cr.line_to(h * .35, -h * .25); cr.stroke()


def _i_cloud(cr, s, h, t):
    cr.move_to(-h * .55, h * .45)
    cr.arc(-h * .5, h * .1, h * .35, math.pi * .5, math.pi * 1.5)
    cr.arc(-h * .05, -h * .25, h * .45, math.pi * 1.05, math.pi * 1.95)
    cr.arc(h * .5, h * .1, h * .35, math.pi * 1.5, math.pi * .5)
    cr.close_path(); cr.stroke()


def _i_bulb(cr, s, h, t):
    cr.arc(0, -h * .2, h * .55, math.pi * .8, math.pi * 2.2); cr.stroke()
    cr.move_to(-h * .3, h * .25); cr.line_to(-h * .25, h * .5); cr.line_to(h * .25, h * .5); cr.line_to(h * .3, h * .25)
    cr.stroke()
    cr.move_to(-h * .22, h * .68); cr.line_to(h * .22, h * .68); cr.stroke()
    glow = 0.5 + 0.5 * math.sin(t * 3)
    cr.set_line_width(max(2, s * .03))
    for a in range(5):
        ang = math.pi * (1.1 + a * .2)
        r1, r2 = h * .72, h * (.82 + .08 * glow)
        cr.move_to(math.cos(ang) * r1, -h * .2 + math.sin(ang) * r1)
        cr.line_to(math.cos(ang) * r2, -h * .2 + math.sin(ang) * r2)
    cr.stroke()


def _i_question(cr, s, h, t):
    cr.set_line_width(max(5, s * .1))
    cr.arc(0, -h * .3, h * .38, math.pi * 1.05, math.pi * 2.35)
    cr.line_to(0, h * .25)
    cr.stroke()
    cr.arc(0, h * .62, h * .09, 0, 2 * math.pi); cr.fill()


def _i_spark(cr, s, h, t):
    rot = t * .6
    cr.rotate(rot)
    for k in range(4):
        cr.save(); cr.rotate(k * math.pi / 2)
        cr.move_to(0, 0); cr.curve_to(h * .1, -h * .3, h * .05, -h * .6, 0, -h * .85)
        cr.curve_to(-h * .05, -h * .6, -h * .1, -h * .3, 0, 0)
        cr.restore()
    cr.fill()


def _i_laptop(cr, s, h, t):
    _rr(cr, -h * .65, -h * .6, h * 1.3, h * .95, h * .08); cr.stroke()
    cr.move_to(-h * .9, h * .55); cr.line_to(h * .9, h * .55); cr.stroke()
    cur = 1 if (t % 1) < .5 else 0
    cr.move_to(-h * .4, -h * .25); cr.line_to(-h * .2, -h * .12); cr.line_to(-h * .4, h * .01); cr.stroke()
    if cur:
        cr.move_to(-h * .1, h * .02); cr.line_to(h * .2, h * .02); cr.stroke()


def _i_users(cr, s, h, t):
    for x, sc in ((-h * .38, .8), (h * .38, .8), (0, 1.0)):
        cr.arc(x, -h * .3 * sc, h * .22 * sc, 0, 2 * math.pi); cr.stroke()
        cr.arc(x, h * .55, h * .4 * sc, math.pi, 2 * math.pi); cr.stroke()


def _i_bell(cr, s, h, t):
    cr.rotate(math.sin(t * 8) * .12 * (1 if (t % 2) < .6 else 0))
    cr.move_to(-h * .6, h * .4)
    cr.curve_to(-h * .45, h * .2, -h * .5, -h * .7, 0, -h * .7)
    cr.curve_to(h * .5, -h * .7, h * .45, h * .2, h * .6, h * .4)
    cr.close_path(); cr.stroke()
    cr.arc(0, h * .55, h * .13, 0, math.pi); cr.stroke()


def _i_law(cr, s, h, t):
    cr.move_to(0, -h * .8); cr.line_to(0, h * .7)
    cr.move_to(-h * .45, h * .7); cr.line_to(h * .45, h * .7)
    cr.move_to(-h * .75, -h * .55); cr.line_to(h * .75, -h * .55); cr.stroke()
    for x in (-h * .6, h * .6):
        cr.move_to(x - h * .22, h * .05); cr.line_to(x, -h * .55); cr.line_to(x + h * .22, h * .05); cr.stroke()
        cr.arc(x, h * .05, h * .22, 0, math.pi); cr.stroke()


def _i_car(cr, s, h, t):
    cr.move_to(-h * .85, h * .25); cr.line_to(-h * .85, -h * .05); cr.line_to(-h * .5, -h * .45)
    cr.line_to(h * .4, -h * .45); cr.line_to(h * .75, -h * .05); cr.line_to(h * .85, h * .25)
    cr.close_path(); cr.stroke()
    for x in (-h * .45, h * .45):
        cr.arc(x, h * .3, h * .18, 0, 2 * math.pi); cr.fill()
