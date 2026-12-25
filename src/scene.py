"""The painted scenes behind page titles, drawn as SVG in code: no image files, licences or downloads.

They are decoration only and never stand for a real sighting. Each scene is a stack of layers (sky, far, mid, subject, front) that the
page moves at different speeds, which gives the depth. The light follows the computer's clock: dawn, day, dusk or night.
"""
import math
import random
from base64 import b64encode
from datetime import datetime
from functools import lru_cache

import config

W, H, BAND_H = 1600, 700, 460            # front scene / page band drawing sizes
PAGE = "#07150f"                         # page background: every scene sinks into it at the bottom

# Light of the day. sky: top, middle, horizon; orb: x, y, radius of sun or moon; tone: colour washed over the tiger's shadow side
LIGHT = {
    "night": dict(sky=("#081a2b", "#174552", "#3c7f78"), orb=(1236, 168, 80), disc="#fdf0cc", halo="#fff3cf", stars=1, ridge=("#27605c", "#1b4d49"),
                  far="#143b36", mid="#0b2623", ground="#0f322e", grass="#0a211c", front="#04100c", mist="#a9d6c8", tone="#061019", rays=0, fly="#ffd873"),
    "dawn": dict(sky=("#2f5673", "#c58e93", "#ffdcae"), orb=(1264, 398, 196), disc="#fff6dc", halo="#ffe9bd", stars=.12, ridge=("#8d8f9c", "#5f7f86"),
                 far="#3f666a", mid="#1f4246", ground="#2c5554", grass="#12302f", front="#05140f", mist="#ffe9d2", tone="#16323c", rays=0, fly="#fff1cc"),
    "day": dict(sky=("#3f93a8", "#93cdc0", "#f4ecc0"), orb=(1200, 122, 56), disc="#fffbe6", halo="#fff7cf", stars=0, ridge=("#86b79a", "#5b9877"),
                far="#377253", mid="#1a4f38", ground="#2f6d47", grass="#14402b", front="#061a10", mist="#fffbe0", tone="#0d2a1c", rays=.75, fly="#fffbe0"),
    "dusk": dict(sky=("#2b2247", "#b34a3d", "#f9ab52"), orb=(1264, 384, 214), disc="#ffe2a0", halo="#ffc36b", stars=.3, ridge=("#8c4148", "#662f40"),
                 far="#482437", mid="#26142a", ground="#371c2c", grass="#190d1c", front="#070a0c", mist="#ffb981", tone="#1a0d1e", rays=0, fly="#ffcf7a"),
}


def phase(now=None):
    """Which light it is by the clock, unless config.SCENE_LIGHT asks for one of them all day."""
    if now is None and config.SCENE_LIGHT in LIGHT:
        return config.SCENE_LIGHT
    h = (now or datetime.now()).hour + (now or datetime.now()).minute / 60
    return "dawn" if 5 <= h < 7.5 else "day" if 7.5 <= h < 16.75 else "dusk" if 16.75 <= h < 19 else "night"


# ------------------------------------------------------------------ building blocks
def _uri(body, h, defs=""):
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {h}' preserveAspectRatio='xMaxYMax slice'>"
           f"<defs>{defs}</defs>{body}</svg>")
    return "data:image/svg+xml;base64," + b64encode(svg.encode()).decode()


def _mirror(shape):
    return shape + f"<g transform='scale(-1,1)'>{shape}</g>"


def _lin(i, stops, x2=0, y2=1):
    return (f"<linearGradient id='{i}' x1='0' y1='0' x2='{x2}' y2='{y2}'>"
            + "".join(f"<stop offset='{o}' stop-color='{c}' stop-opacity='{a}'/>" for o, c, a in stops) + "</linearGradient>")


def _rad(i, stops):
    return f"<radialGradient id='{i}'>" + "".join(f"<stop offset='{o}' stop-color='{c}' stop-opacity='{a}'/>" for o, c, a in stops) + "</radialGradient>"


def _tree(r, x, base, h, colour):
    """A broad-leaved tree: leaning trunk, two boughs and a lumpy crown."""
    lean, w = r.uniform(-.06, .06) * h, h * .035
    top = base - h * .62
    out = [f"<path d='M{x - w:.0f} {base} Q{x + lean * .2:.0f} {base - h * .3:.0f} {x + lean - w * .5:.0f} {top:.0f} h{w:.0f} "
           f"Q{x + lean * .4 + w:.0f} {base - h * .3:.0f} {x + w:.0f} {base}Z'/>"]
    for s in (-1, 1):
        out.append(f"<path d='M{x + lean * .7:.0f} {base - h * .42:.0f} q{s * h * .1:.0f} {-h * .08:.0f} {s * h * .19:.0f} {-h * .24:.0f}' "
                   f"fill='none' stroke='{colour}' stroke-width='{w * .7:.0f}' stroke-linecap='round'/>")
    for _ in range(9):
        a, d = r.uniform(0, math.tau), r.uniform(0, .24) * h
        out.append(f"<ellipse cx='{x + lean + math.cos(a) * d * 1.25:.0f}' cy='{top - h * .1 + math.sin(a) * d * .6:.0f}' "
                   f"rx='{r.uniform(.1, .19) * h:.0f}' ry='{r.uniform(.07, .12) * h:.0f}'/>")
    return f"<g fill='{colour}'>{''.join(out)}</g>"


def _ridge(r, y, amp, colour, h):
    pts, x = [f"M-40 {h + 60}L-40 {y}"], -40
    while x < W + 40:
        n = x + r.randint(150, 280)
        pts.append(f"Q{(x + n) // 2} {y - r.randint(0, amp)} {n} {y + r.randint(-amp // 4, amp // 4)}")
        x = n
    return f"<path fill='{colour}' d='{' '.join(pts)}L{x} {h + 60}Z'/>"


def _grass(r, n, lo, hi, colour, h, x0=-20, x1=W + 20):
    d = []
    for _ in range(n):
        x, t, w, b = r.uniform(x0, x1), r.uniform(lo, hi), r.uniform(5, 10), r.uniform(-45, 45)
        d.append(f"M{x:.0f} {h}Q{x + b * .2:.0f} {h - t * .6:.0f} {x + b:.0f} {h - t:.0f}Q{x + b * .3 + w:.0f} {h - t * .5:.0f} {x + w:.0f} {h}Z")
    return f"<path fill='{colour}' d='{''.join(d)}'/><path fill='{colour}' d='M-40 {h - 6}H{W + 40}V{h + 60}H-40Z'/>"


def _leaf(x, y, length, width, angle, colour):
    return (f"<path transform='translate({x:.0f} {y:.0f}) rotate({angle:.0f})' fill='{colour}' "
            f"d='M0 0C{length * .25:.0f} {-width:.0f} {length * .7:.0f} {-width * .8:.0f} {length:.0f} 0C{length * .7:.0f} {width * .55:.0f} {length * .25:.0f} {width * .7:.0f} 0 0Z'/>")


def _stripe(x0, y0, cx, cy, x1, y1, w, colour="#17100b"):
    """A tapered tiger stripe from point to point, bent through (cx, cy) and `w` thick in the middle."""
    dx, dy = x1 - x0, y1 - y0
    n = math.hypot(dx, dy) or 1
    ox, oy = -dy / n * w, dx / n * w
    return f"<path fill='{colour}' d='M{x0} {y0}Q{cx + ox:.0f} {cy + oy:.0f} {x1} {y1}Q{cx - ox:.0f} {cy - oy:.0f} {x0} {y0}Z'/>"


def _sky(p, h, r, orb=None, clouds=True):
    x, y, rad = orb or p["orb"]
    defs = _lin("s", [(0, p["sky"][0], 1), (.55, p["sky"][1], 1), (1, p["sky"][2], 1)]) + _rad("h", [(0, p["halo"], .75), (.35, p["halo"], .28), (1, p["halo"], 0)])
    stars = "".join(f"<circle cx='{r.randint(0, W)}' cy='{r.randint(0, h // 2)}' r='{r.choice((1, 1, 1.6))}' opacity='{r.uniform(.25, .85) * p['stars']:.2f}'/>" for _ in range(80)) if p["stars"] else ""
    craters = (f"<g fill='#e3d2a4' opacity='.6'><circle cx='{x - 20}' cy='{y - 15}' r='{rad * .21:.0f}'/><circle cx='{x + 20}' cy='{y + 18}' r='{rad * .27:.0f}'/>"
               f"<circle cx='{x + 18}' cy='{y - 28}' r='{rad * .11:.0f}'/></g>") if p["stars"] == 1 else ""
    puffs = ""
    if clouds:
        for _ in range(5):
            cx, cy, k = r.randint(60, W - 200), r.randint(int(h * .1), int(h * .42)), r.uniform(.7, 1.5)
            puffs += "".join(f"<ellipse cx='{cx + a * k:.0f}' cy='{cy + b * k:.0f}' rx='{c * k:.0f}' ry='{d * k:.0f}'/>" for a, b, c, d in ((0, 0, 120, 9), (52, -8, 74, 8), (-60, 7, 90, 6)))
        puffs = f"<g fill='{p['halo']}' opacity='{.1 if p['stars'] == 1 else .32}'>{puffs}</g>"
    return _uri(f"<rect x='-40' y='-40' width='{W + 80}' height='{h + 80}' fill='url(#s)'/><g fill='#fff'>{stars}</g>{puffs}"
                f"<circle cx='{x}' cy='{y}' r='{rad * (5 if rad < 120 else 2.3):.0f}' fill='url(#h)'/><circle cx='{x}' cy='{y}' r='{rad}' fill='{p['disc']}'/>{craters}", h, defs)


def _rays(p, h):
    if not p["rays"]:
        return ""
    r = random.Random(3)
    beams = "".join(f"<path fill='url(#b)' opacity='{r.uniform(.45, 1):.2f}' d='M{x} -40h{w}L{x + w * 2.1 - 520:.0f} {h}h{-w * 2.3:.0f}Z'/>"
                    for x, w in ((760, 60), (930, 110), (1130, 50), (1260, 130), (1480, 80)))
    return _uri(f"<g opacity='{p['rays']}'>{beams}</g>", h, _lin("b", [(0, p["halo"], .5), (.7, p["halo"], .12), (1, p["halo"], 0)]))


# ------------------------------------------------------------------ animals
EYE = "M24 -14C36 -40 72 -42 90 -24C76 -2 42 2 24 -14Z"


def _tiger(p):
    ear = ("<circle cx='92' cy='-104' r='42' fill='#8f4a18'/><circle cx='92' cy='-100' r='25' fill='#1c120b'/>"
           "<ellipse cx='84' cy='-88' rx='13' ry='15' fill='#b9a68a'/>")
    ruff = "<path fill='#cdbb9d' d='M96 -6 C142 10 146 58 118 92 C104 112 84 120 62 122 C92 88 98 44 96 -6Z'/>"
    head = ("<path fill='url(#fur)' d='M0 -142 C70 -142 122 -108 124 -40 C126 6 116 52 88 88 C62 122 30 138 0 138 "
            "C-30 138 -62 122 -88 88 C-116 52 -126 6 -124 -40 C-122 -108 -70 -142 0 -142Z'/>")
    brow = "<path fill='#d9c9ab' d='M24 -40 C40 -66 74 -66 88 -40 C70 -48 44 -46 24 -40Z'/>"
    socket = f"<circle cx='55' cy='-20' r='44' fill='url(#glow)'/><path fill='#140b05' d='{EYE}'/>"
    muzzle = "<ellipse cx='30' cy='74' rx='42' ry='34' fill='#ddcfb5'/>"
    dots = "".join(f"<circle cx='{x}' cy='{y}' r='2.6' fill='#2a1a0f'/>" for x, y in ((34, 70), (48, 66), (44, 80), (58, 76)))
    whisk = "".join(f"<path d='M46 {y} Q98 {y - 12 + i * 9} 150 {y - 14 + i * 20}' stroke='#efe6d3' stroke-width='1.6' fill='none' opacity='.7'/>"
                    for i, y in enumerate((70, 76, 82)))
    stripes = "".join(f"<path fill='#17100b' d='{d}'/>" for d in (
        "M10 -138 C30 -130 44 -112 46 -92 C34 -108 22 -118 8 -124Z", "M8 -112 C24 -106 34 -94 36 -78 C26 -90 18 -96 7 -100Z",
        "M7 -88 C16 -84 22 -76 23 -66 C16 -73 12 -76 6 -78Z", "M70 -126 C88 -112 96 -92 94 -72 C86 -92 78 -104 62 -114Z",
        "M122 -52 C108 -50 98 -42 92 -30 C104 -36 112 -36 124 -34Z", "M125 -16 C108 -14 96 -4 90 10 C102 0 112 0 124 4Z",
        "M120 26 C104 24 92 32 84 46 C98 38 106 40 114 44Z", "M106 62 C94 60 84 66 78 78 C88 72 94 74 98 78Z"))
    nose = ("<path fill='#a65a4c' d='M-24 34 C-12 28 12 28 24 34 C20 50 8 58 0 60 C-8 58 -20 50 -24 34Z'/>"
            "<path d='M0 60 V78 M0 78 C-10 92 -28 94 -38 86 M0 78 C10 92 28 94 38 86' stroke='#2a1a0f' stroke-width='4' fill='none' stroke-linecap='round'/>")
    bridge = "<path fill='#c9752f' opacity='.55' d='M-18 -50 C-10 -10 -20 20 -24 34 H24 C20 20 10 -10 18 -50Z'/>"
    chin = "<ellipse cy='110' rx='34' ry='22' fill='#cdbb9d'/>"
    shade = f"<path fill='{p['tone']}' opacity='.5' d='M22 -142 C80 -138 122 -108 124 -40 C126 6 116 52 88 88 C62 122 30 138 6 138 C62 70 60 -60 22 -142Z'/>"
    body = ("<path fill='url(#coat)' d='M-96 240 C-112 120 -70 20 24 -18 C96 -46 170 -40 214 10 C262 62 288 150 292 250Z'/>"
            + "".join(_stripe(*s) for s in ((128, -34, 118, 40, 142, 110, 12), (164, -30, 168, 50, 196, 126, 13), (200, -4, 212, 70, 236, 140, 12),
                                            (236, 44, 250, 110, 262, 170, 10), (146, 120, 170, 170, 160, 230, 11), (204, 140, 226, 186, 220, 240, 10)))
            + f"<path fill='{p['tone']}' opacity='.45' d='M120 -40C170 -40 200 -10 214 10C262 62 288 150 292 250H150C230 160 200 40 120 -40Z'/>")
    return "".join((body, _mirror(ear), _mirror(ruff), head, bridge, _mirror(brow), _mirror(stripes), chin, _mirror(muzzle), _mirror(dots), nose, shade,
                    _mirror(socket), _mirror(whisk)))


TIGER_DEFS = (_lin("fur", [(0, "#e08a3a", 1), (1, "#a5551c", 1)], x2=1, y2=0) + _lin("coat", [(0, "#b3601f", 1), (1, "#5b2d10", 1)])
              + _rad("glow", [(0, "#ffb52e", .55), (1, "#ffb52e", 0)]))
IRIS = "<ellipse cx='57' cy='-21' rx='17' ry='15' fill='#ffbe3d'/><circle cx='57' cy='-21' r='7.5' fill='#120a04'/>"
GLINT = "<circle cx='51' cy='-27' r='3.6' fill='#fff'/><circle cx='-63' cy='-27' r='3.6' fill='#fff'/>"
LID = f"<path fill='#b8672a' d='{EYE}'/><path fill='none' stroke='#140b05' stroke-width='4' d='M24 -14C42 2 76 -2 90 -24'/>"


def _deer(colour, stag=True):
    """A chital looking left, feet at y=0, about 300 high with antlers."""
    legs = "".join(f"<path d='{d}'/>" for d in (
        "M66 -150C72 -110 70 -78 66 -52L64 0H74L78 -52C84 -84 92 -112 98 -146Z", "M92 -146C96 -104 94 -76 92 -50L94 0H103L104 -50C110 -84 118 -110 122 -146Z",
        "M214 -156C222 -120 240 -104 238 -80C236 -62 230 -52 230 -42L236 0H246L244 -44C246 -60 254 -72 256 -92C258 -118 258 -136 258 -156Z",
        "M196 -150C204 -120 214 -104 210 -80C206 -62 200 -54 200 -42L202 0H212L213 -44C216 -60 226 -74 230 -92C234 -116 236 -134 236 -150Z"))
    body = "M52 -196C70 -216 104 -218 140 -212C186 -206 226 -216 250 -200C272 -184 272 -150 254 -134C214 -124 176 -128 138 -128C104 -128 72 -136 58 -156C48 -170 46 -184 52 -196Z"
    neck = "M60 -148C42 -176 34 -214 30 -250L62 -262C74 -236 92 -218 112 -206Z"
    head = "M66 -268C58 -282 40 -284 28 -274L-4 -250C-10 -244 -8 -236 0 -235L26 -238C42 -240 58 -248 66 -268Z"
    ears = "M56 -272C64 -292 84 -300 96 -294C92 -278 76 -266 60 -264Z"
    tail = "M262 -194C278 -188 282 -168 276 -148C268 -158 260 -172 256 -184Z"
    antlers = ("<g fill='none' stroke-width='6' stroke-linecap='round'><path d='M46 -278C52 -312 92 -330 84 -396'/><path d='M50 -298C38 -308 26 -320 24 -340'/>"
               "<path d='M84 -350C98 -360 110 -374 112 -394'/><path d='M36 -278C34 -314 64 -340 48 -402'/><path d='M36 -300C22 -306 10 -318 6 -334'/>"
               "<path d='M54 -356C44 -364 34 -376 32 -390'/></g>") if stag else ""
    spots = "".join(f"<circle cx='{x}' cy='{y}' r='4.2'/>" for x, y in ((92, -196), (116, -190), (140, -194), (166, -190), (192, -196), (218, -192), (104, -172), (130, -168),
                                                                       (156, -172), (182, -168), (208, -174), (232, -172), (146, -150), (196, -150)))
    return (f"<g fill='{colour}' stroke='{colour}' stroke-width='1.5' stroke-linejoin='round'>{legs}<path d='{body}'/><path d='{neck}'/><path d='{head}'/><path d='{ears}'/>"
            f"<path d='{tail}'/>{antlers}</g><g fill='#fff' opacity='.22'>{spots}</g>")


def _owl(p):
    return ("<path fill='#4a3524' d='M-62 128C-86 60 -86 -18 -62 -62C-58 -84 -66 -104 -74 -122C-52 -118 -36 -108 -24 -96C-8 -100 8 -100 24 -96C36 -108 52 -118 74 -122"
            "C66 -104 58 -84 62 -62C86 -18 86 60 62 128C36 152 -36 152 -62 128Z'/>"
            "<path fill='#b79a72' d='M-38 118C-54 66 -48 12 0 -4C48 12 54 66 38 118C16 134 -16 134 -38 118Z'/>"
            + "".join(f"<path d='M{x - 8} {y}q8 10 16 0' stroke='#6d5236' stroke-width='4' fill='none'/>" for x, y in ((0, 28), (-18, 50), (18, 50), (0, 70), (-22, 90), (22, 90), (0, 108)))
            + _mirror("<circle cx='30' cy='-46' r='34' fill='#c9ae84'/><circle cx='30' cy='-46' r='22' fill='#140d06'/>")
            + "<path fill='#d9912f' d='M-9 -34L9 -34L0 -10Z'/><path fill='#33241a' d='M-62 -40C-92 10 -90 74 -60 124C-68 70 -66 20 -62 -40Z M62 -40C92 10 90 74 60 124C68 70 66 20 62 -40Z'/>"
            f"<path fill='{p['tone']}' opacity='.38' d='M20 -98C52 -118 74 -122 74 -122C66 -104 58 -84 62 -62C86 -18 86 60 62 128C46 142 20 148 0 148C50 80 50 -30 20 -98Z'/>"
            "<path d='M-30 140v18M-18 144v16M18 144v16M30 140v18' stroke='#d9912f' stroke-width='7' stroke-linecap='round'/>")


OWL_IRIS = "<circle cx='30' cy='-46' r='16' fill='#ffbe3d'/><circle cx='30' cy='-46' r='8' fill='#120a04'/><circle cx='24' cy='-53' r='4' fill='#fff'/>"


# ------------------------------------------------------------------ scenes: {layer: data uri}
def _front(p):
    r = random.Random(11)
    far = _ridge(r, 420, 90, p["ridge"][0], H) + _ridge(r, 470, 60, p["ridge"][1], H) + "".join(
        _tree(r, x + r.randint(-30, 30), 500, r.randint(140, 215), p["far"]) for x in range(-20, W + 40, 95))
    mid = _ridge(r, 552, 40, p["ground"], H) + "".join(_tree(r, x + r.randint(-40, 40), 600, r.randint(250, 350), p["mid"]) for x in (30, 200, 420, 650, 880, 1560))
    put = "translate(1264 498) scale(1.16)"
    subject = _grass(r, 150, 60, 150, p["grass"], H) + f"<g transform='{put}'>{_tiger(p)}</g>"
    front = _grass(r, 60, 120, 225, p["front"], H, 1010, 1600) + _tree(r, 1590, 730, 720, p["front"]) + _grass(r, 200, 40, 125, p["front"], H)
    return {"sky": _sky(p, H, r), "far": _uri(far, H), "mid": _uri(mid, H), "rays": _rays(p, H), "subject": _uri(subject, H, TIGER_DEFS),
            "iris": _uri(f"<g transform='{put}'>{_mirror(IRIS)}</g>", H), "glint": _uri(f"<g transform='{put}'>{GLINT}</g>", H),
            "lids": _uri(f"<g transform='{put}'>{_mirror(LID)}</g>", H), "front": _uri(front, H)}


def _forest(p):
    r = random.Random(5)
    far = _ridge(r, 300, 70, p["ridge"][1], BAND_H) + "".join(_tree(r, x, 350, r.randint(110, 170), p["far"]) for x in range(0, W, 110))
    mid = _ridge(r, 372, 30, p["ground"], BAND_H) + "".join(_tree(r, x, 430, r.randint(230, 310), p["mid"]) for x in (60, 330, 620, 905))
    return r, far, mid


def _owl_scene(p):
    r, far, mid = _forest(p)
    put = "translate(1225 222) scale(.98)"
    branch = (f"<path fill='{p['front']}' d='M1640 330C1480 372 1300 392 960 372C1100 384 1180 380 1260 372C1400 356 1520 310 1640 262Z'/>"
              + "".join(_leaf(x, y, l, l * .2, a, p["front"]) for x, y, l, a in ((985, 372, 74, 160), (1010, 374, 80, 205), (1060, 378, 70, 120), (1110, 380, 84, 60), (1390, 352, 90, 80),
                                                                                (1440, 340, 84, 40), (1500, 320, 96, 100), (1330, 366, 80, 130), (1540, 300, 90, -40), (1470, 330, 70, -60))))
    return {"sky": _sky(p, BAND_H, r, (1225, 190, 150)), "far": _uri(far, BAND_H), "mid": _uri(mid, BAND_H), "rays": _rays(p, BAND_H),
            "subject": _uri(f"<g transform='{put}'>{_owl(p)}</g>" + branch, BAND_H), "iris": _uri(f"<g transform='{put}'>{_mirror(OWL_IRIS)}</g>", BAND_H),
            "lids": _uri(f"<g transform='{put}'>" + _mirror("<circle cx='30' cy='-46' r='23' fill='#a88a60'/><path d='M8 -40q22 14 44 0' stroke='#140d06' stroke-width='4' fill='none'/>") + "</g>", BAND_H),
            "front": _uri(_grass(r, 170, 24, 84, p["front"], BAND_H), BAND_H)}


def _deer_scene(p):
    r, far, _ = _forest(p)
    ground = f"<path fill='{p['mid']}' d='M-40 520V392C260 372 520 404 820 388C1080 372 1330 352 1640 372V520Z'/>"
    herd = (f"<g transform='translate(1130 384) scale(.86)'>{_deer(p['front'])}</g><g transform='translate(1420 380) scale(.62)'>{_deer(p['front'], False)}</g>"
            f"<g transform='translate(1010 390) scale(-.5 .5)'>{_deer(p['front'], False)}</g>")
    return {"sky": _sky(p, BAND_H, r, (1230, 235, 165)), "far": _uri(far, BAND_H), "rays": _rays(p, BAND_H), "subject": _uri(ground + herd, BAND_H),
            "front": _uri(_grass(r, 190, 20, 74, p["front"], BAND_H) + _tree(r, 1600, 500, 470, p["front"]), BAND_H)}


def _print(x, y, k, turn, dark, light):
    """One tiger pugmark: four toes and the wide main pad, pressed into the ground."""
    toes = ((-40, -34, 15, 21, -16), (-15, -58, 16, 24, -5), (17, -58, 16, 24, 6), (42, -32, 15, 21, 18))
    def shape(c, o):
        return (f"<g transform='translate({x} {y + o:.1f}) scale({k:.2f} {k * .56:.2f}) rotate({turn})' fill='{c}'>"
                + "".join(f"<ellipse cx='{a}' cy='{b}' rx='{c1}' ry='{d}' transform='rotate({e} {a} {b})'/>" for a, b, c1, d, e in toes)
                + "<path d='M0 -18C24 -20 40 6 46 26C50 44 32 52 18 46C8 42 -8 42 -18 46C-32 52 -50 44 -46 26C-40 6 -24 -20 0 -18Z'/></g>")
    return shape(light, 3.2 * k) + shape(dark, 0)


def _prints_scene(p):
    r, far, mid = _forest(p)
    path = f"<path fill='url(#g)' d='M700 520C900 440 1010 410 1085 352C1110 330 1130 318 1150 306H1196C1190 330 1220 352 1290 384C1400 430 1520 470 1580 520Z'/>"
    marks, y, k, side = "", 452.0, .62, -1
    while k > .09:                                   # left, right, left ... smaller and closer together towards the horizon
        marks = _print(round(1176 - (y - 306) * .34 + side * 74 * k), round(y), k, 12 * k * 2, p["front"], p["halo"]) + marks
        y, k, side = y - 46 * k, k * .845, -side
    defs = _lin("g", [(0, p["sky"][2], .7), (.5, p["sky"][2], .42), (1, p["mid"], .9)])
    return {"sky": _sky(p, BAND_H, r, (1172, 178, 62)), "far": _uri(far, BAND_H), "mid": _uri(mid + _tree(r, 1430, 430, 330, p["mid"]), BAND_H), "rays": _rays(p, BAND_H),
            "subject": _uri(path + marks, BAND_H, defs),
            "front": _uri(_grass(r, 120, 30, 110, p["front"], BAND_H, -20, 760) + _grass(r, 50, 40, 120, p["front"], BAND_H, 1500, 1640), BAND_H)}


def _village_scene(p):
    r, far, _ = _forest(p)

    def hut(x, y, k, lit=True):
        glow = "#ffc65c" if lit else p["ground"]
        return (f"<g transform='translate({x} {y}) scale({k})'><path fill='{p['mid']}' d='M-62 0V-56H62V0Z'/><path fill='{p['front']}' d='M-86 -48C-56 -66 -30 -100 0 -122C30 -100 56 -66 86 -48Z'/>"
                f"<path fill='{glow}' d='M-44 -40h26v22h-26ZM14 -44h24V0H14Z'/>" + (f"<circle cx='-31' cy='-29' r='70' fill='url(#w)'/><circle cx='26' cy='-22' r='76' fill='url(#w)'/>" if lit else "") + "</g>")
    field = f"<path fill='{p['ground']}' d='M-40 520V372C300 350 620 372 900 360C1150 350 1300 340 1640 352V520Z'/>"
    huts = hut(890, 372, .62) + hut(1010, 384, .86) + hut(1160, 378, .7, False) + hut(1262, 394, 1.02)
    tower = (f"<g stroke='{p['front']}' stroke-width='7' fill='{p['front']}'><path d='M1378 392L1396 238M1452 392L1434 238M1384 340L1446 290M1446 340L1384 290' fill='none'/>"
             "<path d='M1380 238H1450V196H1380Z'/><path d='M1366 200L1415 162L1464 200Z'/></g><path fill='#ffc65c' d='M1402 206h26v18h-26Z'/><circle cx='1415' cy='214' r='80' fill='url(#w)'/>")
    wood = "".join(_tree(r, x, 440, h, p["front"]) for x, h in ((1530, 360), (1620, 420)))
    eyes = "".join(f"<circle cx='{x}' cy='396' r='16' fill='url(#w)'/><ellipse cx='{x}' cy='396' rx='6.5' ry='5' fill='#ffc94a'/><circle cx='{x}' cy='396' r='2.4' fill='#120a04'/>" for x in (1540, 1566))
    return {"sky": _sky(p, BAND_H, r, (770, 128, 46)), "far": _uri(far, BAND_H), "rays": _rays(p, BAND_H),
            "subject": _uri(field + huts + tower, BAND_H, _rad("w", [(0, "#ffb84a", .5), (1, "#ffb84a", 0)])),
            "front": _uri(wood + eyes + _grass(r, 150, 18, 62, p["front"], BAND_H), BAND_H, _rad("w", [(0, "#ffb84a", .7), (1, "#ffb84a", 0)]))}


def _trap_scene(p):
    r, far, mid = _forest(p)
    bark = "".join(f"<path d='M{x} -40C{x + r.randint(-14, 14)} 120 {x + r.randint(-14, 14)} 300 {x + r.randint(-20, 20)} 520' stroke='{p['front']}' stroke-width='{r.choice((3, 5, 7))}' fill='none' opacity='.55'/>"
                   for x in range(1170, 1420, 26))
    trunk = f"<path fill='url(#t)' d='M1140 -40C1158 140 1150 320 1104 520H1484C1440 330 1428 140 1440 -40Z'/>" + bark
    leds = "".join(f"<circle cx='{x}' cy='{y}' r='5' fill='#2c0f0d'/><circle cx='{x}' cy='{y}' r='2' fill='#a4433a'/>" for y in (136, 152, 168) for x in range(1246, 1346, 17))
    box = ("<path fill='#14201a' d='M1152 214H1432V250H1152Z' opacity='.92'/><rect x='1208' y='112' width='176' height='246' rx='20' fill='url(#c)'/>"
           "<rect x='1208' y='112' width='176' height='246' rx='20' fill='none' stroke='#0a120d' stroke-width='5'/>"
           "<path fill='#3f5638' opacity='.8' d='M1212 190C1240 176 1250 206 1282 196C1300 190 1300 170 1330 176C1350 180 1360 200 1380 192V236C1350 250 1330 226 1300 240C1270 254 1240 226 1212 244Z'/>"
           "<path fill='#22301f' opacity='.8' d='M1212 300C1240 284 1262 316 1290 300C1320 284 1350 312 1380 296V336C1376 350 1370 354 1362 354H1230C1220 354 1214 348 1212 336Z'/>"
           f"<rect x='1236' y='126' width='120' height='54' rx='8' fill='#0c1410'/>{leds}"
           "<circle cx='1296' cy='236' r='44' fill='#0a100d'/><circle cx='1296' cy='236' r='34' fill='#16241f'/><circle cx='1296' cy='236' r='25' fill='url(#l)'/>"
           "<path d='M1280 220a22 22 0 0 1 20 -8' stroke='#e9fff5' stroke-width='5' fill='none' stroke-linecap='round' opacity='.85'/>"
           "<path fill='#dfe5d6' opacity='.85' d='M1262 318a34 24 0 0 1 68 0Z'/><path d='M1364 112V58' stroke='#0a120d' stroke-width='9' stroke-linecap='round'/>")
    leaves = "".join(_leaf(x, y, l, l * .22, a, p["front"]) for x, y, l, a in ((1600, 60, 190, 170), (1610, 120, 200, 150), (1590, 20, 170, 195), (1040, 470, 150, -70), (1000, 480, 170, -100),
                                                                              (1080, 476, 140, -40), (960, 476, 130, -130), (1560, 470, 190, -110), (1600, 460, 200, -140), (1520, 480, 150, -80)))
    defs = (_lin("t", [(0, p["mid"], 1), (.45, "#3a2a1c", 1), (1, p["front"], 1)], x2=1, y2=0) + _lin("c", [(0, "#5a7350", 1), (1, "#2c3d29", 1)], x2=1, y2=1)
            + _rad("l", [(0, "#7fe0d0", .95), (.5, "#1f6f78", 1), (1, "#07181c", 1)]))
    beam = _uri("<path fill='url(#v)' d='M1262 206L380 20V452L1262 262Z'/>", BAND_H, _lin("v", [(0, "#ffe6b0", 0), (1, "#ffe6b0", .34)], x2=1, y2=0))
    return {"sky": _sky(p, BAND_H, r, (640, 120, 48)), "far": _uri(far, BAND_H), "mid": _uri(mid, BAND_H), "beam": beam, "subject": _uri(trunk + box, BAND_H, defs),
            "front": _uri(leaves + _grass(r, 150, 20, 80, p["front"], BAND_H), BAND_H)}


def _eyes_scene(p):
    """Total darkness between leaves, and something looking back into the camera."""
    r = random.Random(9)
    tones = ("#0c2a21", "#0a221b", "#071a14", "#05120d")
    def bush(n, tone, y0, y1, l0, l1):
        return "".join(_leaf(r.uniform(-60, W + 60), r.uniform(y0, y1), r.uniform(l0, l1), r.uniform(16, 34), r.uniform(-165, -15), tone) for _ in range(n))
    back = f"<rect x='-40' y='-40' width='{W + 80}' height='{BAND_H + 80}' fill='#04100c'/><ellipse cx='1200' cy='210' rx='620' ry='300' fill='url(#m)'/>" + bush(70, tones[0], 160, 520, 120, 260)
    def pair(x, y, k, c, tilt=0):
        one = f"<circle r='30' fill='url(#e{c})'/><path fill='{'#ffc648' if c == 'a' else '#9fe88a'}' d='M-15 2C-8 -11 8 -11 15 -1C8 10 -8 10 -15 2Z'/><ellipse rx='2.6' ry='7' fill='#0a0704'/>"
        return f"<g transform='translate({x} {y}) rotate({tilt}) scale({k})'><g transform='translate(-24 0)'>{one}</g><g transform='translate(24 0) scale(-1 1)'>{one}</g></g>"
    defs = _rad("ea", [(0, "#ffb52e", .8), (1, "#ffb52e", 0)]) + _rad("eg", [(0, "#8fe07a", .7), (1, "#8fe07a", 0)])
    b = "<g fill='none' stroke='#eef3ea' stroke-width='4' opacity='.85'><path d='M1010 146V104H1052M1368 104H1410V146M1410 300V342H1368M1052 342H1010V300'/></g><path d='M1200 223h20M1210 213v20' stroke='#eef3ea' stroke-width='2.5' opacity='.8'/>"
    return {"sky": _uri(back, BAND_H, _rad("m", [(0, "#1f5b4c", .75), (1, "#1f5b4c", 0)])), "eyesa": _uri(pair(1210, 222, 1.7, "a", -3) + pair(1500, 150, .6, "g", 6), BAND_H, defs),
            "eyesb": _uri(pair(905, 292, .72, "g", 4) + pair(1420, 372, .8, "a", 2) + pair(720, 150, .42, "a"), BAND_H, defs),
            "mid": _uri(bush(60, tones[1], 330, 540, 150, 290), BAND_H),
            "front": _uri(bush(60, tones[2], 420, 580, 180, 330) + "".join(_leaf(x, y, l, l * .16, a, tones[3]) for x, y, l, a in ((1640, 40, 420, 165), (1640, -20, 380, 150), (1650, 120, 360, 178), (-20, 460, 300, -40), (1640, 420, 380, -150), (1560, 480, 340, -110))) + b, BAND_H)}


def _stripes_scene(p):
    """Extreme close-up: one tiger eye and its stripes."""
    r = random.Random(21)
    fur = "".join(f"<path d='M{x:.0f} {y:.0f}q{r.uniform(-34, -14):.0f} {r.uniform(-6, 12):.0f} {r.uniform(-70, -40):.0f} {r.uniform(4, 30):.0f}' stroke='{r.choice(('#f2a552', '#c56d22', '#8e4513'))}' stroke-width='{r.uniform(1.5, 3):.1f}' fill='none' opacity='.35'/>"
                  for x, y in ((r.uniform(300, W + 60), r.uniform(-20, BAND_H)) for _ in range(420)))
    stripes = "".join(_stripe(*s, "#120b07") for s in (
        (560, -30, 700, 60, 900, 92, 26), (690, -40, 830, 20, 1010, 40, 22), (470, 90, 640, 130, 850, 150, 24), (430, 210, 600, 210, 800, 214, 22), (470, 330, 640, 300, 830, 282, 24), (560, 470, 700, 372, 880, 342, 26),
        (760, 500, 860, 420, 1000, 398, 22), (900, -40, 1010, -10, 1130, 2, 18), (1500, -40, 1470, 40, 1390, 92, 26), (1640, 20, 1560, 90, 1470, 128, 26), (1660, 150, 1580, 180, 1500, 196, 22),
        (1660, 300, 1570, 280, 1486, 268, 22), (1640, 440, 1540, 390, 1440, 352, 26), (1440, 520, 1390, 440, 1300, 402, 22), (1320, -40, 1300, 0, 1240, 26, 18)))
    white = "<path fill='#ead9b8' opacity='.92' d='M930 176C1010 60 1190 24 1330 72C1400 98 1440 140 1452 176C1380 120 1290 96 1190 104C1080 112 1000 140 930 176Z'/><path fill='#ead9b8' opacity='.8' d='M960 268C1040 356 1200 388 1330 340C1270 392 1120 420 1020 366C980 344 960 306 960 268Z'/>"
    lid = "<path fill='#0b0603' d='M902 236C980 112 1150 84 1290 116C1370 136 1430 180 1462 222C1400 196 1390 206 1370 226C1310 320 1120 350 1010 296C970 276 930 250 902 236Z'/>"
    globe = "<path fill='#f1dfae' d='M968 232C1040 146 1160 126 1268 150C1326 164 1366 190 1384 214C1330 300 1130 322 1034 280C1002 266 982 248 968 232Z'/>"
    shade = "<path fill='#0b0603' opacity='.42' d='M968 232C1040 146 1160 126 1268 150C1326 164 1366 190 1384 214C1330 182 1130 158 968 232Z'/>"
    rays = "".join(f"<path d='M{1190 + math.cos(a) * 46:.0f} {224 + math.sin(a) * 46:.0f}L{1190 + math.cos(a) * 120:.0f} {224 + math.sin(a) * 120:.0f}' stroke='{r.choice(('#fff0b0', '#b45a08', '#7c3a05'))}' stroke-width='3' opacity='.5'/>"
                   for a in (i * math.tau / 54 for i in range(54)))
    iris = (f"<g clip-path='url(#k)'><circle cx='1190' cy='224' r='132' fill='#3a1c05'/><circle cx='1190' cy='224' r='125' fill='url(#i)'/>{rays}<circle cx='1190' cy='224' r='42' fill='#080402'/></g>")
    defs = (_lin("f", [(0, "#6b3110", 1), (.5, "#c96f22", 1), (1, "#e28f3c", 1)], x2=1, y2=0))
    idefs = _rad("i", [(0, "#ffe07a", 1), (.45, "#f7a823", 1), (.85, "#c56a0c", 1), (1, "#6b3206", 1)]) + "<clipPath id='k'><path d='M968 232C1040 146 1160 126 1268 150C1326 164 1366 190 1384 214C1330 300 1130 322 1034 280C1002 266 982 248 968 232Z'/></clipPath>"
    return {"sky": _uri(f"<rect x='-40' y='-40' width='{W + 80}' height='{BAND_H + 80}' fill='url(#f)'/>{fur}", BAND_H, defs), "mid": _uri(white + stripes, BAND_H), "subject": _uri(lid + globe, BAND_H),
            "iris": _uri(iris, BAND_H, idefs), "glint": _uri(shade + "<ellipse cx='1158' cy='186' rx='20' ry='15' fill='#fff'/><circle cx='1222' cy='256' r='7' fill='#fff' opacity='.7'/>", BAND_H)}


def _map_scene(p):
    """A paper-cut relief of hills with contour edges, a river and a walked trail."""
    import cv2
    import numpy as np
    q = 4
    yy, xx = np.mgrid[-10:BAND_H // q + 10, -10:W // q + 10].astype(float) * q
    hills = ((1180, 190, 250, 150, 1.0), (1420, 330, 210, 130, .72), (880, 360, 230, 120, .6), (560, 120, 260, 130, .52), (1540, 80, 170, 110, .6), (240, 330, 240, 140, .5))
    z = sum(a * np.exp(-((xx - x) ** 2 / (2 * (sx * .62) ** 2) + (yy - y) ** 2 / (2 * (sy * .62) ** 2))) for x, y, sx, sy, a in hills)
    z += .035 * np.sin(xx / 70) * np.cos(yy / 52) + .16
    bed = np.array([(1000, -60), (1015, 20), (960, 100), (968, 180), (1030, 250), (1040, 330), (985, 400), (1000, 540)], float)
    ys = np.linspace(-60, 540, 90)
    xs = np.interp(ys, bed[:, 1], bed[:, 0]) + 9 * np.sin(ys / 38)
    d2 = np.min((xx[..., None] - xs) ** 2 + (yy[..., None] - ys) ** 2, axis=-1)
    z *= 1 - np.exp(-d2 / (2 * 34 ** 2))
    low, high = (12, 44, 38), (150, 196, 142)
    out, n = [], 11
    for i in range(n):
        level = .12 + i * .1
        cs, _ = cv2.findContours((z > level).astype("uint8"), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        d = ""
        for c in cs:
            pts = [(float(a) * q - 40, float(b) * q - 40) for a, b in cv2.approxPolyDP(c, .8, True)[:, 0]]
            if len(pts) < 5:
                continue
            mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(pts, pts[1:] + pts[:1])]
            d += f"M{mids[-1][0]:.0f} {mids[-1][1]:.0f}" + "".join(f"Q{a[0]:.0f} {a[1]:.0f} {m[0]:.0f} {m[1]:.0f}" for a, m in zip(pts, mids)) + "Z"
        t = i / (n - 1)
        col = "#" + "".join(f"{round(a + (b - a) * t ** 1.25):02x}" for a, b in zip(low, high))
        out.append(f"<path transform='translate(5 9)' fill='#02100c' opacity='.42' d='{d}'/><path fill='{col}' d='{d}'/>")
    river = "<path d='M" + "L".join(f"{x:.0f} {y:.0f}" for x, y in zip(xs, ys)) + "' stroke='#3a9db5' stroke-width='22' fill='none' stroke-linejoin='round'/>"
    trail = "<path d='M1300 470C1330 420 1290 380 1236 356C1190 334 1204 296 1232 276C1258 256 1222 226 1186 200' stroke='#ffb14a' stroke-width='6' stroke-dasharray='2 15' stroke-linecap='round' fill='none'/>"
    ground = f"<rect x='-40' y='-40' width='{W + 80}' height='{BAND_H + 80}' fill='#0a2620'/>"
    return {"sky": _uri(ground + river, BAND_H), "far": _uri("".join(out[:4]), BAND_H), "mid": _uri("".join(out[4:8]), BAND_H), "subject": _uri("".join(out[8:]) + trail, BAND_H)}


SCENES = {"front": _front, "owl": _owl_scene, "deer": _deer_scene, "prints": _prints_scene, "village": _village_scene, "trap": _trap_scene,
          "eyes": _eyes_scene, "stripes": _stripes_scene, "map": _map_scene}


@lru_cache(maxsize=40)
def layers(kind, light="night"):
    """{layer name: data URI} of one scene, back to front. Unknown names fall back to the owl."""
    return {k: v for k, v in SCENES.get(kind, _owl_scene)(LIGHT[light]).items() if v}
