"""Image cards for the bot (Pillow). Posted as normal attachments, so they show for everyone
no matter their Discord embed settings.

Everything is drawn at 2x and scaled down so edges are smooth. Fonts live in assets/fonts,
medal icons in emoji_assets (the same files uploaded as bot emojis)."""
import datetime
import functools
import io
import os
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

_HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(_HERE, "assets", "fonts")
ICON_DIR = os.path.join(_HERE, "emoji_assets")

S = 2                      # supersampling factor
W = 980                    # card width (1x pixels)
PAD = 32

BG = (14, 17, 23)
PANEL = (23, 27, 38)
PANEL2 = (30, 35, 50)
TRACK = (44, 50, 70)
TEXT = (232, 236, 244)
MUTED = (139, 147, 167)
GREEN = (61, 220, 132)
YELLOW = (245, 197, 66)
RED = (255, 92, 92)
BLUE = (90, 169, 255)
PURPLE = (181, 131, 255)
ORANGE = (255, 150, 70)
TEAL = (64, 214, 214)

GRADE_COLORS = {"S": YELLOW, "A": GREEN, "B": TEAL, "C": BLUE, "D": ORANGE, "F": RED}

_font_cache = {}
_icon_cache = {}


def _mpl_font_dir():
    try:
        import matplotlib
        return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    except Exception:
        return ""


_MPL = _mpl_font_dir()

# Per weight: primary font first, then fallbacks that cover more of Unicode (symbols, math, Greek, Cyrillic...)
_CHAINS = {
    "r": [os.path.join(FONT_DIR, "Inter-Regular.otf"), os.path.join(_MPL, "DejaVuSans.ttf"),
          os.path.join(_MPL, "STIXGeneral.ttf")],
    "s": [os.path.join(FONT_DIR, "Inter-SemiBold.otf"), os.path.join(_MPL, "DejaVuSans-Bold.ttf"),
          os.path.join(_MPL, "STIXGeneralBol.ttf")],
    "b": [os.path.join(FONT_DIR, "Inter-Bold.otf"), os.path.join(_MPL, "DejaVuSans-Bold.ttf"),
          os.path.join(_MPL, "STIXGeneralBol.ttf")],
}


@functools.lru_cache(maxsize=None)
def _cmap(path):
    try:
        from fontTools.ttLib import TTFont
        return frozenset(TTFont(path, lazy=True).getBestCmap().keys())
    except Exception:
        return frozenset()


def _font_at(path, size):
    key = (path, size)
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(path, size * S)
        except Exception:
            _font_cache[key] = ImageFont.load_default()
    return _font_cache[key]


def _font(weight, size):
    return _font_at(_CHAINS[weight][0], size)


def _runs(text, weight):
    """Clean a string and split it into [(text, font_path)] runs, using the first font in the chain that has
    each character. Characters no font has (or invisible/private-use ones) are dropped instead of drawn as boxes."""
    text = unicodedata.normalize("NFKC", str(text))   # fancy styled letters -> plain letters where possible
    chain = _CHAINS[weight]
    out = []
    for ch in text:
        if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn") or ch == "\ufe0f":
            continue
        if ch == " ":
            path = out[-1][1] if out else chain[0]
        else:
            path = next((fp for fp in chain if ord(ch) in _cmap(fp)), None)
            if path is None:
                continue
        if out and out[-1][1] == path:
            out[-1] = (out[-1][0] + ch, path)
        else:
            out.append((ch, path))
    if out:
        out[0] = (out[0][0].lstrip(), out[0][1])
        out[-1] = (out[-1][0].rstrip(), out[-1][1])
        out = [r for r in out if r[0]]
    return out


def _icon(name, size):
    key = (name, size)
    if key not in _icon_cache:
        try:
            im = Image.open(os.path.join(ICON_DIR, name + ".png")).convert("RGBA")
            _icon_cache[key] = im.resize((size * S, size * S), Image.LANCZOS)
        except Exception:
            _icon_cache[key] = None
    return _icon_cache[key]


class _Canvas:
    def __init__(self, height):
        self.im = Image.new("RGB", (W * S, height * S), BG)
        self.d = ImageDraw.Draw(self.im)

    # --- primitives (all coordinates in 1x pixels) ---
    def rect(self, x, y, w, h, fill, r=14, outline=None):
        self.d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], radius=r * S, fill=fill,
                                 outline=outline, width=S if outline else 0)

    def text(self, x, y, s, weight="r", size=16, fill=TEXT, anchor="la"):
        runs = _runs(s, weight)
        if not runs:
            return
        if len(runs) == 1:
            self.d.text((x * S, y * S), runs[0][0], font=_font_at(runs[0][1], size), fill=fill, anchor=anchor)
            return
        # mixed fonts: lay the runs out left to right on a shared baseline
        total = sum(self.d.textlength(t, font=_font_at(fp, size)) for t, fp in runs)
        h, v = anchor[0], anchor[1]
        px = x * S
        px -= total if h == "r" else total / 2 if h == "m" else 0
        asc, desc = _font(weight, size).getmetrics()
        base = y * S + (asc if v == "a" else (asc - desc) / 2 if v == "m" else 0)
        for t, fp in runs:
            f = _font_at(fp, size)
            self.d.text((px, base), t, font=f, fill=fill, anchor="ls")
            px += self.d.textlength(t, font=f)

    def text_w(self, s, weight="r", size=16):
        return sum(self.d.textlength(t, font=_font_at(fp, size)) for t, fp in _runs(s, weight)) / S

    def bar(self, x, y, w, h, frac, color):
        self.rect(x, y, w, h, TRACK, r=h // 2)
        frac = max(0.0, min(1.0, frac))
        if frac > 0:
            self.rect(x, y, max(h, w * frac), h, color, r=h // 2)

    def rank_pill(self, right, y, rank):
        """Right-aligned rank badge ending at x=right. Medal icon for top 3, '#N' pill otherwise."""
        label = f"#{rank}"
        fw = self.text_w(label, "b", 15)
        medal = {1: "medal_1", 2: "medal_2", 3: "medal_3"}.get(rank)
        ic = _icon(medal, 22) if medal else None
        w = fw + 22 + (26 if ic else 0)
        x = right - w
        self.rect(x, y, w, 28, PANEL2 if not ic else (52, 46, 28) if rank == 1 else PANEL2, r=14)
        tx = x + 11
        if ic:
            self.im.paste(ic, (int((x + 8) * S), int((y + 3) * S)), ic)
            tx = x + 34
        self.text(tx, y + 14, label, "b", 15, TEXT if not ic else YELLOW if rank == 1 else TEXT, anchor="lm")
        return w

    def spark(self, x, y, w, h, values, color, fill_base=PANEL):
        """Tiny trend line with a soft area underneath and a dot on the latest value. Needs 2+ values."""
        vals = [v for v in (values or []) if v is not None]
        if len(vals) < 2:
            return
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1
        pts = []
        for i, v in enumerate(vals):
            px = x + w * i / (len(vals) - 1)
            py = y + h - (h * (v - lo) / span if hi != lo else h / 2)
            pts.append((px * S, py * S))
        poly = pts + [((x + w) * S, (y + h) * S), (x * S, (y + h) * S)]
        soft = tuple(int(fill_base[i] * 0.78 + color[i] * 0.22) for i in range(3))
        self.d.polygon(poly, fill=soft)
        self.d.line(pts, fill=color, width=int(2.4 * S), joint="curve")
        ex, ey = pts[-1]
        r = 4 * S
        self.d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=color)

    def tile(self, x, y, w, h, label, value, accent, sub=None, rank=None, value_size=34, sub2=None, sub2_color=MUTED,
             spark=None):
        self.rect(x, y, w, h, PANEL)
        if spark:
            self.spark(x + w - 200, y + h - 50, 170, 32, spark, accent)
        self.rect(x, y + 16, 5, h - 32, accent, r=3)
        self.text(x + 24, y + 18, label.upper(), "s", 13, MUTED)
        self.text(x + 24, y + 40, value, "b", value_size, TEXT)
        if sub:
            self.text(x + 24, y + h - (52 if sub2 else 30), sub, "r", 14, accent)
        if sub2:
            self.text(x + 24, y + h - 30, sub2, "s", 14, sub2_color)
        if rank:
            self.rank_pill(x + w - 16, y + 14, rank)

    def finish(self, height):
        im = self.im.crop((0, 0, W * S, height * S))
        return im.resize((W, height), Image.LANCZOS)


def _wrap(c, text, weight, size, max_w):
    """Greedy word wrap using the card's own text measuring."""
    lines, cur = [], ""
    for word in str(text).split():
        trial = f"{cur} {word}".strip()
        if cur and c.text_w(trial, weight, size) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def _fmt(n):
    try:
        return f"{int(n):,}"
    except Exception:
        return str(n)


def _n(raw):
    """Raw stat string like '+2,815,373' -> int, 0 on failure."""
    try:
        return int(str(raw).replace("+", "").replace(",", "").strip())
    except Exception:
        return 0


# ============================================================
# PROGRESS CARD
# ============================================================
def _trim_white_frame(pic):
    """Game profile pictures come with white bars around the art, which show as white patches in a round
    frame. The bars differ per side (some pictures have them only left and right, or on one side), so each
    side is trimmed on its own. A side is only trimmed when the art behind it starts with a hard edge:
    a logo drawn on a white background keeps its space."""
    pic = pic.convert("RGBA")
    flat = Image.new("RGBA", pic.size, (255, 255, 255, 255))
    flat.alpha_composite(pic)
    pic = flat.convert("RGB")
    r, g, b = ImageChops.invert(pic).split()
    ink = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 40 else 0)
    left, top, right, bottom = 0, 0, *pic.size
    smallest = min(pic.size) * 0.3

    def bar(line):
        """How many entries at the start of `line` (share of non-white, 0-255) are a white bar."""
        n = 0
        while n < len(line) and line[n] < 10:          # under 4% non-white: allows JPEG specks
            n += 1
        soft = max(2, len(line) // 60)                  # the art's edge is blurred by JPEG
        behind = line[n + soft:n + 3 * soft]
        if not n or not behind or sum(behind) / len(behind) < 90:
            return 0
        return n + soft

    for _ in range(3):          # trimming one side changes the shares on the others
        w, h = right - left, bottom - top
        part = ink.crop((left, top, right, bottom))
        cols = part.resize((w, 1), Image.BOX).tobytes()
        rows = part.resize((1, h), Image.BOX).tobytes()
        a, b_, c, d = bar(cols), bar(cols[::-1]), bar(rows), bar(rows[::-1])
        if w - a - b_ < smallest or h - c - d < smallest or not (a or b_ or c or d):
            break
        left, right, top, bottom = left + a, right - b_, top + c, bottom - d
    return pic.crop((left, top, right, bottom))


class _WideCanvas(_Canvas):
    """The !progress canvas: its own width, plus soft gloss and glow. Effects are drawn on small
    local layers, never full-canvas ones, to keep memory low on Railway."""

    def __init__(self, width, height):
        self.w, self.h = width, height
        self.im = Image.new("RGB", (width * S, height * S), BG)
        self.d = ImageDraw.Draw(self.im)

    def finish(self):
        return self.im.resize((self.w, self.h), Image.LANCZOS)

    def fit(self, s, weight, size, max_w, smallest=16):
        """(text, size) that fits max_w: shrink first, then cut with '...'."""
        while size > smallest and self.text_w(s, weight, size) > max_w:
            size -= 1
        if self.text_w(s, weight, size) > max_w:
            while s and self.text_w(s + "...", weight, size) > max_w:
                s = s[:-1]
            s = s.rstrip() + "..."
        return s, size

    @staticmethod
    def _fade(w, h, top, bottom):
        """Vertical L-mode gradient from `top` to `bottom` (0-255)."""
        return Image.linear_gradient("L").resize((w, h)).point(lambda v: int(top + (bottom - top) * v / 255))

    def panel(self, x, y, w, h, r=16):
        pw, ph = w * S, h * S
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], r * S, fill=255)
        inner = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(inner).rounded_rectangle([3, 3, pw - 4, ph - 4], r * S - 3, fill=255)
        face = Image.new("RGB", (pw, ph), PANEL)
        face.paste((255, 255, 255), (0, 0), self._fade(pw, ph, 11, 0))
        face.paste((255, 255, 255), (0, 0), ImageChops.multiply(ImageChops.subtract(mask, inner),
                                                               self._fade(pw, ph, 30, 8)))
        self.im.paste(face, (x * S, y * S), mask)

    def glow(self, x, y, w, h, color, blur=16, strength=0.35, round_=False):
        """Soft halo of `color` around a box (or circle), drawn before the shape itself."""
        m = blur * 2
        lw, lh = int(w + 2 * m), int(h + 2 * m)          # 1x is plenty for something blurred
        layer = Image.new("L", (lw, lh), 0)
        box = [m, m, m + w, m + h]
        ld = ImageDraw.Draw(layer)
        if round_:
            ld.ellipse(box, fill=int(255 * strength))
        else:
            ld.rounded_rectangle(box, min(w, h) / 2, fill=int(255 * strength))
        layer = layer.filter(ImageFilter.GaussianBlur(blur / 2)).resize((lw * S, lh * S), Image.BICUBIC)
        self.im.paste(color, (int((x - m) * S), int((y - m) * S)), layer)

    def hair(self, x, y, w=0, h=0):
        line = tuple(int(PANEL[i] * 0.9 + 255 * 0.1) for i in range(3))
        self.d.rectangle([x * S, y * S, (x + w) * S + (0 if w else 1), (y + h) * S + (0 if h else 1)], fill=line)

    def meter(self, x, y, w, h, frac, color, glow=False):
        """Progress bar with a light-to-solid shine."""
        self.rect(x, y, w, h, TRACK, r=h / 2)
        frac = max(0.0, min(1.0, frac or 0))
        if frac <= 0:
            return
        fw = max(h, w * frac)
        if glow:
            self.glow(x, y, fw, h, color, 16, 0.5)
        pw, ph = int(fw * S), int(h * S)
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], ph / 2, fill=255)
        face = Image.new("RGB", (pw, ph), color)
        face.paste((255, 255, 255), (0, 0), self._fade(pw, ph, 89, 0))
        self.im.paste(face, (int(x * S), int(y * S)), mask)

    def pill(self, y, rank, left=None, right=None, h=32):
        """Rank badge placed by its left or right edge. Medal for the top 3."""
        if not rank:
            return 0
        label = f"#{rank}"
        ic = _icon(f"medal_{rank}", 22) if rank in (1, 2, 3) else None
        w = self.text_w(label, "b", 18) + 24 + (26 if ic else 0)
        x = left if left is not None else right - w
        self.rect(x, y, w, h, (52, 46, 28) if rank == 1 else PANEL2, r=h / 2)
        if ic:
            self.im.paste(ic, (int((x + 9) * S), int((y + (h - 22) / 2) * S)), ic)
        self.text(x + w - 12, y + h / 2 + 6.5, label, "b", 18, YELLOW if rank == 1 else TEXT, anchor="rs")
        return w

    def day_chart(self, x, y, w, h, days, color):
        """Trend line with a day under each point. days = [(iso date, value)], oldest first. Points are spaced
        by date, so a day without data shows as a gap. Returns False when there's nothing to draw."""
        pts = []
        for iso, v in days or []:
            try:
                pts.append((datetime.date.fromisoformat(str(iso)[:10]), v))
            except ValueError:
                continue
        if len(pts) < 2 or pts[0][0] == pts[-1][0]:
            return False
        span = (pts[-1][0] - pts[0][0]).days
        lo, hi = min(v for _d, v in pts), max(v for _d, v in pts)
        spot = [(x + w * (d - pts[0][0]).days / span, y + (h * (1 - (v - lo) / (hi - lo)) if hi != lo else h / 2))
                for d, v in pts]
        pw, ph = int(w * S), int(h * S)
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).polygon([(0, ph)] + [((a - x) * S, (b - y) * S) for a, b in spot] + [(pw, ph)], fill=255)
        self.im.paste(color, (int(x * S), int(y * S)), ImageChops.multiply(mask, self._fade(pw, ph, 85, 12)))
        line = [(a * S, b * S) for a, b in spot]
        self.d.line(line, fill=color, width=2 * S, joint="curve")
        for i, (a, b) in enumerate(line):
            r = (4 if i == len(line) - 1 else 2.5) * S
            self.d.ellipse([a - r, b - r, a + r, b + r], fill=color)
        # day numbers; the month is written on the first and last one and whenever it changes
        labels, month = [], None
        for i, (d, _v) in enumerate(pts):
            full = d.month != month or i == len(pts) - 1
            month = d.month
            text = f"{d.day} {d:%b}" if full else str(d.day)
            labels.append((spot[i][0], text, self.text_w(text, "s", 13)))
        end = labels[-1][0] - labels[-1][2] / 2
        used = -1e9
        for i, (lx, text, tw) in enumerate(labels):
            last = i == len(labels) - 1
            if not last and (lx - tw / 2 < used + 7 or lx + tw / 2 > end - 7):
                continue
            self.text(lx, y + h + 20, text, "s", 13, TEXT if last else MUTED, anchor="ms")
            used = lx + tw / 2
        return True

    def avatar(self, cx, cy, r, data, name):
        """Round profile picture; the first letter of the name when there is no usable picture."""
        size = 2 * r * S
        pic = None
        if data:
            try:
                pic = Image.open(io.BytesIO(data))
                if max(pic.size) > 4096:
                    raise ValueError("picture too large")
                pic = ImageOps.fit(_trim_white_frame(pic), (size, size), Image.LANCZOS)
            except Exception:
                pic = None
        if pic is not None:
            mask = Image.new("L", (size * 2, size * 2), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, size * 2 - 1, size * 2 - 1], fill=255)
            self.im.paste(pic, (int((cx - r) * S), int((cy - r) * S)), mask.resize((size, size), Image.LANCZOS))
        else:
            self.d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=PANEL2)
            runs = _runs(name, "b")
            letter = next((ch for t, _f in runs for ch in t if ch.isalnum()), "?")
            self.text(cx, cy + r * 0.34, letter.upper(), "b", int(r * 0.95), MUTED, anchor="ms")
        r += 1
        self.d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], outline=(62, 70, 94), width=2 * S)


def _nice_date(iso, with_year=False):
    """'2026-12-11' -> '11 Dec'. Anything unreadable is returned as it came."""
    try:
        d = datetime.date.fromisoformat(str(iso)[:10])
        return f"{d.day} {d:%b}" + (f" {d.year}" if with_year else "")
    except Exception:
        return str(iso or "")


def _date_span(start, end):
    """'11 Dec - 25 Dec', with years when the range isn't fully inside the current year."""
    this_year = str(datetime.date.today().year)
    old = any(str(v or "")[:4] != this_year for v in (start, end))
    return f"{_nice_date(start, old)} – {_nice_date(end, old)}"


def _pct(x):
    """100.0 -> '100', 97.25 -> '97.2'"""
    s = f"{x:.1f}"
    return s[:-2] if s.endswith(".0") else s


def _tier_split(split):
    if not split or not (split[0] or split[1]):
        return None
    return f"T4 {_fmt(split[0] or 0)}  ·  T5 {_fmt(split[1] or 0)}"


def render_progress_card(d):
    """d keys (all optional unless noted):
    tag, name(req), season(req), start, end, account_id, single_day, avatar(bytes)
    grade: {letter, score}
    power(int), power_gain(int), power_rank, power_now(int), power_now_date
    merits(str), enemy_merits(str), merits_pct(str), merits_rank
    kills, deads, healed (str), kills_rank, deads_rank, healed_rank
    deads_split, healed_split: (t4, t5); mana_est(int) -- shown under Healed
    deads_req: {deaths, required, level('good'|'mid'|'bad'), done}, deads_days: [(iso date, int)] oldest first
    troops: [(label, int, rank)], others: [(label, int, rank|None)]
    rss: [(label, str)], rss_total(int); coins(str), pets(str), decos(str)
    Returns BytesIO PNG."""
    cw, m, g = 1260, 28, 16
    iw = cw - 2 * m
    warn = 44 + g if d.get("single_day") else 0
    c = _WideCanvas(cw, m + 120 + g + warn + 416 + g + 88 + m)
    y = m

    # ---------- header: picture + name | grade | power ----------
    c.panel(m, y, iw, 120)
    name = str(d.get("name") or "Unknown")
    c.avatar(m + 70, y + 60, 42, d.get("avatar"), name)
    tx = m + 134
    title, size = c.fit(f"{d.get('tag') or ''} {name}".strip(), "b", 34, 405, 22)
    c.text(tx, y + 54, title, "b", size, TEXT, anchor="ls")
    sub, size = c.fit(f"Season {d.get('season')}  ·  {_date_span(d.get('start'), d.get('end'))}", "r", 17, 405, 14)
    c.text(tx, y + 82, sub, "r", size, MUTED, anchor="ls")
    if d.get("account_id"):
        c.text(tx, y + 104, f"ID {d['account_id']}", "s", 16, BLUE, anchor="ls")

    if d.get("grade"):
        letter = d["grade"]["letter"]
        gcol = GRADE_COLORS.get(letter, MUTED)
        gx, gy, gr = m + iw / 2, y + 60, 40
        c.glow(gx - gr, gy - gr, 2 * gr, 2 * gr, gcol, 20, 0.22, round_=True)
        c.d.ellipse([(gx - gr) * S, (gy - gr) * S, (gx + gr) * S, (gy + gr) * S],
                    fill=tuple(int(PANEL[i] * 0.72 + gcol[i] * 0.28) for i in range(3)), outline=gcol, width=3 * S)
        c.text(gx, gy + 16.5, letter, "b", 46, gcol, anchor="ms")

    peak, gain, now = d.get("power"), d.get("power_gain"), d.get("power_now")
    right = m + iw - 26
    if peak or gain:
        px = right
        w = c.pill(y + 20, d.get("power_rank"), right=px)
        px -= w + 14 if w else 0
        c.text(px, y + 42, "POWER", "s", 16, MUTED, anchor="rs")
        px -= c.text_w("POWER", "s", 16) + 11
        c.text(px, y + 45, _fmt(peak) if peak else f"+{_fmt(gain)}", "b", 30, TEXT, anchor="rs")
        if peak:
            c.text(right, y + 78, f"+{_fmt(gain)} This Season" if gain else "No New Peak This Season", "r", 17,
                   GREEN if gain else MUTED, anchor="rs")
    if peak and now:
        diff = now - peak
        when = f"  ·  {_nice_date(d['power_now_date'])}" if d.get("power_now_date") else ""
        c.text(right, y + 102, f"Now {_fmt(now)}  ({'+' if diff >= 0 else '−'}{_fmt(abs(diff))} Vs Peak{when})",
               "r", 16, RED if diff < 0 else GREEN, anchor="rs")
    y += 120 + g

    if d.get("single_day"):
        c.rect(m, y, iw, 44, (58, 46, 20))
        c.text(m + 24, y + 22, "Only 1 Day Of Data Available, Showing Absolute Values", "s", 17, YELLOW, anchor="lm")
        y += warn

    # ---------- left: merits / kills / deads / healed ----------
    lw, rh = 650, 104
    c.panel(m, y, lw, 4 * rh)
    # The number is Enemy Merits when known: total merits also counts merit trading with friendlies.
    total_m, enemy = _n(d.get("merits")), d.get("enemy_merits")
    if enemy:
        merits = _n(enemy)
        parts = [f"{_pct(merits / total_m * 100)}% Real Merits"] if total_m else []
        if peak:
            parts.append(f"{merits / peak * 100:.1f}% Of Power")
    else:
        merits = total_m if d.get("merits") else None
        parts = [f"{str(d['merits_pct']).lstrip('+')} Of Power"] if merits and d.get("merits_pct") else []
    mana = f"Mana Spent {_fmt(d['mana_est'])}" if d.get("mana_est") else None
    rows = [("MERITS", merits, d.get("merits_rank"), "  ·  ".join(parts), None, BLUE),
            ("KILLS", d.get("kills"), d.get("kills_rank"), None, None, ORANGE),
            ("DEADS", d.get("deads"), d.get("deads_rank"), _tier_split(d.get("deads_split")), None, RED),
            ("HEALED", d.get("healed"), d.get("healed_rank"), _tier_split(d.get("healed_split")), mana, PURPLE)]
    for i, (lab, val, rk, s1, s2, col) in enumerate(rows):
        ry = y + i * rh
        if i:
            c.hair(m + 24, ry, w=lw - 48)
        c.rect(m, ry + 20, 5, rh - 40, col, r=3)
        if s2 and not s1:
            s1, s2 = s2, None
        off = -15 if s2 else 0 if s1 else 15
        c.text(m + 28, ry + 47 + off, lab, "s", 18, TEXT, anchor="ls")
        c.pill(ry + 25 + off, rk, left=m + 28 + c.text_w(lab, "s", 18) + 16)
        if s1:
            c.text(m + 28, ry + 76 + off, s1, "s" if s1 == mana else "r", 17, PURPLE if s1 == mana else MUTED,
                   anchor="ls")
        if s2:
            c.text(m + 28, ry + 86, s2, "s", 17, PURPLE, anchor="ls")
        shown = "—" if val in (None, "") else val if isinstance(val, str) else _fmt(val)
        c.text(m + lw - 26, ry + 66, shown.lstrip("+"), "b", 40, TEXT if shown != "—" else MUTED, anchor="rs")

    # ---------- right top: deads requirement ----------
    rx = m + lw + g
    rw = m + iw - rx
    c.panel(rx, y, rw, 196)
    x0, x1 = rx + 26, rx + rw - 26
    c.text(x0, y + 40, "DEADS REQUIREMENT", "s", 16, MUTED, anchor="ls")
    dr = d.get("deads_req")
    col = RED
    if dr:
        col = GREEN if dr.get("done") else {"good": GREEN, "mid": YELLOW, "bad": RED}.get(dr.get("level"), RED)
        frac = dr["deaths"] / dr["required"] if dr["required"] else 0
        c.text(x1, y + 42, "Done" if dr.get("done") else f"{_m(dr['required'] - dr['deaths'])} To Go", "b", 22, col,
               anchor="rs")
        c.text(x0 - 1, y + 78, f"{_fmt(dr['deaths'])} / {_fmt(dr['required'])}", "b", 27, TEXT, anchor="ls")
        c.text(x1, y + 76, f"{_pct(frac * 100)}%", "s", 18, MUTED, anchor="rs")
        c.meter(x0, y + 94, x1 - x0, 12, frac, col, glow=True)
    else:
        c.text(x0, y + 78, "Not Available Yet", "s", 20, MUTED, anchor="ls")
    if c.day_chart(rx + 130, y + 120, rw - 178, 44, d.get("deads_days"), col):
        c.text(x0, y + 146, "LAST DAYS", "s", 13, MUTED, anchor="ls")

    # ---------- right bottom: troop merits ----------
    ty = y + 196 + g
    c.panel(rx, ty, rw, 204)
    c.text(x0, ty + 38, "TROOP MERITS", "s", 16, MUTED, anchor="ls")
    # T4/T5 Dead is already on the Deads row
    troops = [t for t in (d.get("troops") or []) if t[1]] + \
             [t for t in (d.get("others") or []) if t[1] and t[0] != "T4/T5 Dead"]
    colors = {"Infantry": BLUE, "Cavalry": ORANGE, "Archer": GREEN, "Magic": PURPLE}
    step, first, ph = (46, 76, 30) if len(troops) <= 3 else (37, 74, 28) if len(troops) == 4 else (30, 69, 26)
    top = max([t[1] for t in troops] or [1])
    for i, (lab, val, rk) in enumerate(troops):
        by = ty + first + i * step
        c.text(x0, by, lab, "s", 19, TEXT, anchor="ls")
        c.meter(rx + 120, by - 12, rw - 354, 12, val / top, colors.get(lab, TEAL))
        c.text(rx + rw - 108, by, _fmt(val), "b", 20, TEXT, anchor="rs")
        c.pill(by - 7 - ph / 2, rk, right=rx + rw - 22, h=ph)
    if not troops:
        c.text(x0, ty + 76, "Not Available Yet", "s", 20, MUTED, anchor="ls")
    y += 416 + g

    # ---------- small print: resources + achievements ----------
    c.panel(m, y, iw, 88)
    mid = m + iw * 0.56

    def strip(x, right_, items, most):
        items = [(a, str(b).lstrip("+") if b not in (None, "") else "n/a") for a, b in items]
        size_ = 17
        while True:
            used = sum(c.text_w(a, "r", size_) + 8 + c.text_w(b, "s", size_) for a, b in items)
            gap = min(most, (right_ - x - used) / max(1, len(items) - 1))
            if gap >= 12 or size_ <= 12:
                break
            size_ -= 1
        for a, b in items:
            c.text(x, y + 63, a, "r", size_, MUTED, anchor="ls")
            x += c.text_w(a, "r", size_) + 8
            c.text(x, y + 63, b, "s", size_, TEXT, anchor="ls")
            x += c.text_w(b, "s", size_) + gap

    c.text(m + 24, y + 32, "RESOURCES GATHERED", "s", 14, MUTED, anchor="ls")
    if d.get("rss_total"):
        c.text(mid - 28, y + 32, f"Total {_fmt(d['rss_total'])}", "s", 15, GREEN, anchor="rs")
    if d.get("rss"):
        strip(m + 24, mid - 28, d["rss"], 30)
    else:
        c.text(m + 24, y + 63, "Not Available Yet", "r", 17, MUTED, anchor="ls")
    c.hair(mid, y + 20, h=48)
    c.text(mid + 24, y + 32, "ACHIEVEMENTS", "s", 14, MUTED, anchor="ls")
    strip(mid + 24, m + iw - 24, [("Coins", d.get("coins")), ("Pets", d.get("pets")), ("Decorations", d.get("decos"))], 26)

    out = io.BytesIO()
    c.finish().save(out, "PNG")
    out.seek(0)
    return out


def _m(n):
    n = float(n)
    return f"{n / 1e6:.2f}M" if abs(n) >= 1e6 else f"{n:,.0f}"


# ============================================================
# LEADERBOARD CARD
# ============================================================
def date_span(start, end):
    """Readable date range for card subtitles: '11 Dec - 25 Dec'."""
    return _date_span(start, end)


def _blend(a, b, t):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


def _rank_arrow(c, right, y, delta, size=15):
    """Places moved: green triangle up / red triangle down with the number, ending at x=right."""
    if not delta:
        return
    col = GREEN if delta > 0 else RED
    num = str(abs(delta))
    c.text(right, y, num, "s", size, col, anchor="rs")
    x, m, k = right - c.text_w(num, "s", size) - 15, y - size * 0.36, 5
    pts = [(x, m + k - 1), (x + 10, m + k - 1), (x + 5, m - k)] if delta > 0 else \
          [(x, m - k + 1), (x + 10, m - k + 1), (x + 5, m + k)]
    c.d.polygon([(px * S, py * S) for px, py in pts], fill=col)


def _fill_row(c, x, y, w, h, frac, color, me):
    """A list row whose background fills up with colour in proportion to the value."""
    base = _blend(PANEL, (255, 255, 255), 0.025)
    c.rect(x, y, w, h, base, r=12)
    frac = max(0.0, min(1.0, frac))
    if frac > 0:
        pw, ph = int(max(24, w * frac) * S), int(h * S)
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], 12 * S, fill=255)
        shade = Image.linear_gradient("L").rotate(90).resize((pw, ph)).point(lambda v: int((0.35 + 0.65 * v / 255) * 81))
        face = Image.new("RGB", (pw, ph), base)
        face.paste(color, (0, 0), shade)
        c.im.paste(face, (int(x * S), int(y * S)), mask)
    if me:
        c.d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], 12 * S, outline=color, width=3)


def render_leaderboard_card(d):
    """Leaderboard image for !top* and !stop*.
    layout: "stop" = two compact columns (whole server), anything else = one roomy list with pictures.
    title, subtitle, accent(rgb), group(bool)
    rows: [{name, val, me(bool), level('good'|'mid'|'bad'|None), delta(int|None, stop only),
            sub(str|None), avatar(bytes|None) -- both only in the roomy list}] sorted high -> low
    me_row: {rank, val} for the viewer, shown in the header; legend(bool): deads colours; footer(str)
    Returns BytesIO PNG."""
    rows = d.get("rows") or []
    accent = d.get("accent") or GOLD_DEFAULT
    two = d.get("layout") == "stop"
    cw, m, g = 1260, 28, 16
    iw = cw - 2 * m
    if two:
        per = (len(rows) + 1) // 2
        rh, bar_h = 52, 46
    else:
        per = len(rows)
        rh = 70 if per <= 14 else 58
        bar_h = rh - 6
    panel_h = per * rh + 20
    notes = _wrap(_Canvas(1), d["footer"], "r", 16, iw - 8) if d.get("footer") else []
    foot_h = (26 if d.get("legend") else 0) + 24 * len(notes)
    c = _WideCanvas(cw, m + 104 + g + panel_h + (g + foot_h if foot_h else 0) + m - (8 if foot_h else 0))
    y = m

    # ---------- header ----------
    c.panel(m, y, iw, 104)
    c.glow(m, y + 20, 5, 64, accent, 12, 0.35)
    c.rect(m, y + 20, 5, 64, accent, r=3)
    title, size = c.fit(str(d.get("title") or "Leaderboard"), "b", 34, 640, 22)
    c.text(m + 28, y + 50, title, "b", size, TEXT, anchor="ls")
    if d.get("group"):
        gx = m + 28 + c.text_w(title, "b", size) + 18
        w = c.text_w("GROUP", "b", 14) + 26
        c.rect(gx, y + 24, w, 28, _blend(PANEL, accent, 0.18), r=14)
        c.text(gx + w / 2, y + 43, "GROUP", "b", 14, accent, anchor="ms")
    sub, size = c.fit(str(d.get("subtitle") or ""), "r", 18, 840, 14)
    c.text(m + 28, y + 82, sub, "r", size, MUTED, anchor="ls")
    me = d.get("me_row")
    if me:
        right = m + iw - 26
        w = c.pill(y + 22, me["rank"], right=right)
        c.text(right - w - 12, y + 44, "YOUR RANK", "s", 16, MUTED, anchor="rs")
        c.text(right, y + 84, _fmt(me["val"]), "b", 26, TEXT, anchor="rs")
    y += 104 + g

    # ---------- list ----------
    top = max([r["val"] for r in rows] or [1]) or 1
    levels = {"good": GREEN, "mid": YELLOW, "bad": RED}
    columns = [rows[:per], rows[per:]] if two else [rows]
    colw = (iw - g) // 2 if two else iw
    rank = 0
    for k, column in enumerate(columns):
        if not column:
            continue
        x = m + k * (colw + g)
        c.panel(x, y, colw, panel_h)
        for j, r in enumerate(column):
            rank += 1
            ry = y + 13 + j * rh
            _fill_row(c, x + 12, ry, colw - 24, bar_h, r["val"] / top, levels.get(r.get("level"), accent), r.get("me"))
            mid = ry + bar_h / 2
            if two:
                ic_size, cx_, base, num, name_x, name_size = 28, x + 42, mid + 7, 18, x + 74, 20
            else:
                ic_size, cx_, base, num, name_x, name_size = 36, m + 48, mid + 8, 22, m + 152, 24
            medal = _icon(f"medal_{rank}", ic_size) if rank <= 3 else None
            if medal:
                c.im.paste(medal, (int((cx_ - ic_size / 2) * S), int((mid - ic_size / 2) * S)), medal)
            else:
                c.text(cx_, base, str(rank), "b", num, MUTED, anchor="ms")
            if two:
                shown = _fmt(r["val"])
                c.text(x + colw - 72, base, shown, "b", 21, TEXT, anchor="rs")
                _rank_arrow(c, x + colw - 28, base, r.get("delta"))
                name_w = x + colw - 72 - c.text_w(shown, "b", 21) - 18 - name_x
            else:
                c.avatar(m + 110, mid, 23 if rh == 70 else 20, r.get("avatar"), str(r["name"]))
                shown = _fmt(r["val"])
                right = m + iw - 36
                c.text(right, base, shown, "b", 28, TEXT, anchor="rs")
                edge = min(right - 214, right - c.text_w(shown, "b", 28) - 30)
                if r.get("sub"):
                    c.text(edge, base - 1, r["sub"], "r", 17, _blend(MUTED, TEXT, 0.4), anchor="rs")
                    edge -= c.text_w(r["sub"], "r", 17) + 24
                name_w = edge - name_x
            name, size = c.fit(str(r["name"]), "s", name_size, name_w, 15)
            c.text(name_x, base, name, "s", size, TEXT, anchor="ls")
    y += panel_h + g

    # ---------- small print ----------
    if d.get("legend"):
        x = m + 4
        for col, label in ((GREEN, "Requirement Met"), (YELLOW, "On Pace"), (RED, "Behind")):
            c.d.ellipse([x * S, (y + 4) * S, (x + 10) * S, (y + 14) * S], fill=col)
            c.text(x + 18, y + 14, label, "r", 16, MUTED, anchor="ls")
            x += 18 + c.text_w(label, "r", 16) + 26
        y += 26
    for line in notes:
        c.text(m + 4, y + 14, line, "r", 16, MUTED, anchor="ls")
        y += 24

    out = io.BytesIO()
    c.finish().save(out, "PNG")
    out.seek(0)
    return out


GOLD_DEFAULT = (245, 197, 66)


def _fit(c, s, weight, size, max_w):
    """Shrink font size until text fits max_w (min 12); returns (text, size)."""
    s = str(s)
    while c.text_w(s, weight, size) > max_w and size > 12:
        size -= 1
    return s, size


# ============================================================
# COMPARE CARD (head to head)
# ============================================================
def render_compare_card(d):
    """Two players head to head.
    a, b: {name, tag, avatar(bytes|None)}; subtitle
    rows: [(label, a_val, b_val)] or [(label, a_val, b_val, a_sub, b_sub)] -- the higher number wins the row
    Returns BytesIO PNG."""
    rows = [tuple(r) + (None,) * (5 - len(r)) for r in d["rows"]]
    cw, m, g = 1260, 28, 16
    iw, mid, rh = cw - 2 * m, cw / 2, 66
    c = _WideCanvas(cw, m + 136 + g + len(rows) * rh + 20 + m)
    y = m

    # ---------- header: player | score | player ----------
    c.panel(m, y, iw, 136)
    wins = (sum(r[1] > r[2] for r in rows), sum(r[2] > r[1] for r in rows))
    for who, col, left in ((d["a"], BLUE, True), (d["b"], ORANGE, False)):
        cx = m + 76 if left else m + iw - 76
        c.glow(cx - 46, y + 22, 92, 92, col, 18, 0.28, round_=True)
        c.avatar(cx, y + 68, 46, who.get("avatar"), str(who["name"]))
        c.d.ellipse([(cx - 47) * S, (y + 21) * S, (cx + 47) * S, (y + 115) * S], outline=col, width=3 * S)
        tx, anchor = (m + 142, "ls") if left else (m + iw - 142, "rs")
        name, size = c.fit(str(who["name"]), "b", 32, 290, 20)
        tag = str(who.get("tag") or "")
        c.text(tx, y + (68 if tag else 79), name, "b", size, col, anchor=anchor)
        if tag:
            c.text(tx, y + 98, tag, "s", 18, MUTED, anchor=anchor)
    c.text(mid - 24, y + 68, str(wins[0]), "b", 48, TEXT if wins[0] >= wins[1] else MUTED, anchor="rs")
    c.text(mid, y + 64, "–", "b", 32, MUTED, anchor="ms")
    c.text(mid + 24, y + 68, str(wins[1]), "b", 48, TEXT if wins[1] >= wins[0] else MUTED, anchor="ls")
    if wins[0] == wins[1]:
        verdict, size = "Dead Even", 18
    else:
        who, size = c.fit(str((d["a"] if wins[0] > wins[1] else d["b"])["name"]), "s", 18, 235, 14)
        verdict = f"{who} Wins"
    c.text(mid, y + 94, verdict, "s", size, YELLOW, anchor="ms")
    sub, size = c.fit(str(d.get("subtitle") or ""), "r", 15, 300, 12)
    c.text(mid, y + 117, sub, "r", size, MUTED, anchor="ms")
    y += 136 + g

    # ---------- one line per stat, bars grow out from the middle ----------
    c.panel(m, y, iw, len(rows) * rh + 20)
    inner, reach = 112, 246          # half the label column, longest bar
    for i, (label, av, bv, asub, bsub) in enumerate(rows):
        ry = y + 10 + i * rh
        if i:
            c.hair(m + 24, ry, w=iw - 48)
        top = max(av, bv, 1)
        text, size = c.fit(str(label), "s", 16, 2 * inner - 16, 12)
        c.text(mid, ry + rh / 2 + 6, text, "s", size, MUTED, anchor="ms")
        for val, other, small, col, left in ((av, bv, asub, BLUE, True), (bv, av, bsub, ORANGE, False)):
            won = val > other
            shade = col if val >= other else _blend(TRACK, col, 0.45)
            by = ry + rh / 2 - 6
            x0 = mid - inner - reach if left else mid + inner
            c.rect(x0, by, reach, 12, TRACK, r=6)
            if val > 0:
                fw = max(12, reach * val / top)
                c.meter(x0 + reach - fw if left else x0, by, fw, 12, 1, shade, glow=won)
            edge, anchor = (m + 28, "ls") if left else (m + iw - 28, "rs")
            c.text(edge, ry + (33 if small else 42), _fmt(val), "b", 25, TEXT if val >= other else MUTED, anchor=anchor)
            if small:
                c.text(edge, ry + 53, small, "r", 14, MUTED, anchor=anchor)

    out = io.BytesIO()
    c.finish().save(out, "PNG")
    out.seek(0)
    return out


# ============================================================
# EVENTS CARD (timeline)
# ============================================================
def _chip(c, x, y, text, color=MUTED, fill=PANEL2):
    w = c.text_w(text, "s", 13) + 22
    c.rect(x, y, w, 26, fill, r=13)
    c.text(x + 11, y + 13, text, "s", 13, color, anchor="lm")
    return w + 8


def _human_delta(seconds):
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def render_events_card(d):
    """d: now (datetime, UTC), events: [{name, dt (datetime UTC), repeat(str|None), lead(int minutes|None),
    channel(str), ping(str)}] sorted by time, tz_label (str), total (int)."""
    from datetime import timedelta
    now = d["now"]
    evs = d["events"]
    c = _Canvas(3000)
    y = PAD

    c.rect(PAD, y, W - 2 * PAD, 96, PANEL)
    c.rect(PAD, y + 20, 5, 56, BLUE, r=3)
    c.text(PAD + 28, y + 22, "Upcoming Events", "b", 30, TEXT)
    c.text(PAD + 28, y + 62, f"{d.get('tz_label', 'UTC')}  ·  as of {now.strftime('%a %d %b, %H:%M')}", "r", 15, MUTED)
    cnt = f"{d.get('total', len(evs))} scheduled"
    w = c.text_w(cnt, "b", 13) + 28
    c.rect(W - PAD - 28 - w, y + 34, w, 28, PANEL2, r=14)
    c.text(W - PAD - 28 - w / 2, y + 48, cnt, "b", 13, BLUE, anchor="mm")
    if d.get("pages", 1) > 1:
        pg = f"Page {d.get('page', 1)}/{d['pages']}"
        pw = c.text_w(pg, "b", 13) + 28
        c.rect(W - PAD - 28 - w - 10 - pw, y + 34, pw, 28, PANEL2, r=14)
        c.text(W - PAD - 28 - w - 10 - pw / 2, y + 48, pg, "b", 13, TEXT, anchor="mm")
    y += 96 + 16

    if not evs:
        c.rect(PAD, y, W - 2 * PAD, 90, PANEL)
        c.text(W / 2, y + 45, "Nothing scheduled", "s", 18, MUTED, anchor="mm")
        y += 106
    else:
        rest = evs
        if d.get("hero", True):
            # hero: next event
            e = evs[0]
            rest = evs[1:]
            secs = (e["dt"] - now).total_seconds()
            soon = secs < 3600
            accent = ORANGE if soon else GREEN
            hh = 132
            c.rect(PAD, y, W - 2 * PAD, hh, PANEL)
            c.rect(PAD, y, 6, hh, accent, r=3)
            c.text(PAD + 30, y + 20, "NEXT UP", "s", 13, MUTED)
            nm = _fit(c, e["name"], "b", 32, 560)
            c.text(PAD + 30, y + 44, nm[0], "b", nm[1], TEXT)
            c.text(W - PAD - 30, y + 24, _human_delta(secs), "b", 44, accent, anchor="ra")
            c.text(W - PAD - 30, y + 80, "until it starts", "r", 14, MUTED, anchor="ra")
            c.text(PAD + 30, y + 92, f"{e['dt'].strftime('%a %d %b · %H:%M')}", "s", 16, MUTED)
            cx = PAD + 30 + c.text_w(f"{e['dt'].strftime('%a %d %b · %H:%M')}", "s", 16) + 20
            for chip in _event_chips(e):
                cx += _chip(c, cx, y + 88, chip[0], chip[1])
            y += hh + 16

        # grouped by day
        groups = {}
        for e in rest:
            groups.setdefault(e["dt"].date(), []).append(e)
        for day, items in groups.items():
            delta_days = (day - now.date()).days
            label = "TODAY" if delta_days == 0 else "TOMORROW" if delta_days == 1 else day.strftime("%A").upper()
            c.text(PAD + 6, y + 6, f"{label}  ·  {day.strftime('%d %b')}", "s", 13, MUTED)
            y += 28
            rh = 70
            ph = len(items) * rh + 8
            c.rect(PAD, y, W - 2 * PAD, ph, PANEL)
            ry = y + 4
            for i, e in enumerate(items):
                c.text(PAD + 28, ry + 22, e["dt"].strftime("%H:%M"), "b", 22, BLUE, anchor="lm")
                nm = _fit(c, e["name"], "b", 19, 380)
                c.text(PAD + 130, ry + 22, nm[0], "b", nm[1], TEXT, anchor="lm")
                c.text(W - PAD - 28, ry + 22, f"in {_human_delta((e['dt'] - now).total_seconds())}", "s", 15, MUTED, anchor="rm")
                cx = PAD + 130
                for chip in _event_chips(e):
                    cx += _chip(c, cx, ry + 36, chip[0], chip[1])
                if i < len(items) - 1:
                    c.d.line([(PAD + 28) * S, (ry + rh - 2) * S, (W - PAD - 28) * S, (ry + rh - 2) * S], fill=TRACK, width=S)
                ry += rh
            y += ph + 14

    more = d.get("total", len(evs)) - len(evs) if d.get("pages", 1) <= 1 else 0
    if more > 0:
        c.text(PAD + 6, y + 4, f"+ {more} more not shown", "r", 13, MUTED)
        y += 24
    y += 14
    out = io.BytesIO()
    c.finish(max(y, 200)).save(out, "PNG", optimize=True)
    out.seek(0)
    return out


def _event_chips(e):
    chips = []
    if e.get("repeat"):
        chips.append((f"↻ {e['repeat']}", PURPLE))
    chips.append((f"{e['lead']}m before" if e.get("lead") else "no reminder", MUTED if not e.get("lead") else TEAL))
    if e.get("channel"):
        chips.append((f"#{e['channel']}", MUTED))
    if e.get("ping"):
        chips.append((e["ping"], YELLOW))
    return chips


# ============================================================
# GENERIC EMBED -> IMAGE (used to convert the bot's info embeds in one place)
# ============================================================
import re as _re
from datetime import datetime as _dt, timezone as _tz

_MAX_PAGE_H = 1900


def _md_clean(text):
    """Discord markdown -> plain text suitable for drawing."""
    t = str(text or "")

    def _ts(m):
        try:
            d = _dt.fromtimestamp(int(m.group(1)), _tz.utc)
        except Exception:
            return ""
        style = m.group(2) or "f"
        if style in ("t", "T"):
            return d.strftime("%H:%M UTC")
        if style in ("d", "D"):
            return d.strftime("%d %b %Y")
        return d.strftime("%a %d %b %Y, %H:%M UTC")
    t = _re.sub(r"<t:(\d+)(?::([a-zA-Z]))?>", _ts, t)
    t = _re.sub(r"<a?:\w+:\d+>", "", t)                  # custom emoji
    t = _re.sub(r"<@&\d+>", "@role", t)
    t = _re.sub(r"<@!?\d+>", "@user", t)
    t = _re.sub(r"<#\d+>", "#channel", t)
    t = t.replace("```", "")
    t = _re.sub(r"\*\*(.+?)\*\*", r"\1", t, flags=_re.S)
    t = _re.sub(r"__(.+?)__", r"\1", t, flags=_re.S)
    t = _re.sub(r"(?<!\w)_(?!_)(.+?)(?<!_)_(?!\w)", r"\1", t)
    t = _re.sub(r"(?<![\w*])\*(?!\*)(.+?)(?<!\*)\*(?![\w*])", r"\1", t)
    t = t.replace("`", "").replace("~~", "")
    t = _re.sub(r"[ \t]+\n", "\n", t)
    return t.strip()


def _wrap(c, text, weight, size, max_w):
    lines = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        cur = ""
        for word in para.split(" "):
            test = (cur + " " + word).strip() if cur else word
            if c.text_w(test, weight, size) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def render_embed_pages(d):
    """d: title, description, fields[{name, value, inline}], footer, color (rgb tuple or None).
    Returns a list of BytesIO PNG pages (usually one)."""
    probe = _Canvas(10)
    accent = d.get("color") or BLUE
    inner = W - 2 * PAD
    LH = 21  # line height at 15px

    blocks = []   # (height, draw_fn)

    # ---- header
    title = _md_clean(d.get("title") or "")
    desc = _md_clean(d.get("description") or "")
    dlines = _wrap(probe, desc, "r", 15, inner - 56) if desc else []
    head_h = 28 + 40 + (len(dlines) * LH + 12 if dlines else 0) + 24

    def draw_header(c, y, cont=False):
        c.rect(PAD, y, inner, head_h, PANEL)
        c.rect(PAD, y + 20, 5, head_h - 40, accent, r=3)
        size = 30
        t = title + ("  (cont.)" if cont else "")
        while c.text_w(t, "b", size) > inner - 60 and size > 18:
            size -= 2
        c.text(PAD + 28, y + 22, t, "b", size, TEXT)
        if dlines and not cont:
            ty = y + 66
            for ln in dlines:
                c.text(PAD + 28, ty, ln, "r", 15, MUTED)
                ty += LH
        return head_h

    # ---- fields: group consecutive inline ones (max 3 per row)
    rows = []
    cur = []
    for f in d.get("fields") or []:
        if f.get("inline"):
            cur.append(f)
            if len(cur) == 3:
                rows.append(cur)
                cur = []
        else:
            if cur:
                rows.append(cur)
                cur = []
            rows.append([f])
    if cur:
        rows.append(cur)

    for row in rows:
        n = len(row)
        colw = (inner - 16 * (n - 1)) // n
        laid = []
        max_h = 0
        for f in row:
            name = _md_clean(f.get("name") or "").replace("​", "").strip()
            val_lines = _wrap(probe, _md_clean(f.get("value") or ""), "r", 15, colw - 44)
            h = 18 + (24 if name else 0) + len(val_lines) * LH + 14
            laid.append((name, val_lines, h))
            max_h = max(max_h, h)

        def draw_row(c, y, laid=laid, colw=colw, max_h=max_h):
            for i, (name, vl, h) in enumerate(laid):
                x = PAD + i * (colw + 16)
                c.rect(x, y, colw, max_h, PANEL)
                ty = y + 16
                if name:
                    nm = _fit(c, name.upper(), "s", 12, colw - 44)
                    c.text(x + 22, ty, nm[0], "s", nm[1], accent)
                    ty += 24
                for ln in vl:
                    c.text(x + 22, ty, ln, "r", 15, TEXT)
                    ty += LH
            return max_h
        blocks.append((max_h, draw_row))

    footer = _md_clean(d.get("footer") or "")
    flines = _wrap(probe, footer, "r", 13, inner - 8) if footer else []

    # ---- paginate
    pages, cur_blocks, cur_h = [], [], head_h + 16
    for h, fn in blocks:
        if cur_blocks and cur_h + h + 16 > _MAX_PAGE_H:
            pages.append(cur_blocks)
            cur_blocks, cur_h = [], 76 + 16
        cur_blocks.append((h, fn))
        cur_h += h + 16
    pages.append(cur_blocks)

    out = []
    for pi, pb in enumerate(pages):
        total_h = (head_h if pi == 0 else 76) + 16 + sum(h + 16 for h, _ in pb) + (len(flines) * 19 + 16 if pi == len(pages) - 1 else 0) + PAD
        c = _Canvas(total_h + 40)
        y = PAD
        if pi == 0:
            y += draw_header(c, y) + 16
        else:
            c.rect(PAD, y, inner, 60, PANEL)
            c.rect(PAD, y + 14, 5, 32, accent, r=3)
            c.text(PAD + 28, y + 30, f"{title}  ·  page {pi + 1}/{len(pages)}", "b", 20, TEXT, anchor="lm")
            y += 60 + 16
        for h, fn in pb:
            y += fn(c, y) + 16
        if pi == len(pages) - 1:
            for ln in flines:
                c.text(PAD + 4, y, ln, "r", 13, MUTED)
                y += 19
        buf = io.BytesIO()
        c.finish(y + PAD // 2).save(buf, "PNG", optimize=True)
        buf.seek(0)
        out.append(buf)
    return out


# ============================================================
# SCOREBOARD CARD (whole group, graded)
# ============================================================
def render_scoreboard_card(d):
    """The whole group graded on one image.
    title, subtitle, footer
    rows: [{name, avatar(bytes|None), grade{letter,score}|None, merits, merits_sub(str|None), deads, healed,
            deads_pct(0-1+)|None, level('good'|'mid'|'bad'|None), me(bool), no_data(bool)}] sorted best first
    Returns BytesIO PNG."""
    rows = d.get("rows") or []
    cw, m, g = 1260, 28, 16
    iw = cw - 2 * m
    rh = 74 if len(rows) <= 14 else 62
    panel_h = 40 + len(rows) * rh + 12
    notes = _wrap(_Canvas(1), d["footer"], "r", 16, iw - 8) if d.get("footer") else []
    foot_h = 28 + 24 * len(notes)
    c = _WideCanvas(cw, m + 104 + g + panel_h + g + foot_h + m - 8)
    y = m

    # ---------- header ----------
    c.panel(m, y, iw, 104)
    c.glow(m, y + 20, 5, 64, YELLOW, 12, 0.35)
    c.rect(m, y + 20, 5, 64, YELLOW, r=3)
    title, size = c.fit(str(d.get("title") or "Group Scoreboard"), "b", 34, 640, 22)
    c.text(m + 28, y + 50, title, "b", size, TEXT, anchor="ls")
    sub, size = c.fit(str(d.get("subtitle") or ""), "r", 18, 840, 14)
    c.text(m + 28, y + 82, sub, "r", size, MUTED, anchor="ls")
    right = m + iw - 26
    mine = next(((i + 1, r) for i, r in enumerate(rows) if r.get("me")), None)
    if mine:
        w = c.pill(y + 22, mine[0], right=right)
        c.text(right - w - 12, y + 44, "YOUR RANK", "s", 16, MUTED, anchor="rs")
        if mine[1].get("grade"):
            letter = mine[1]["grade"]["letter"]
            c.text(right, y + 84, f"Grade {letter}", "b", 24, GRADE_COLORS.get(letter, TEXT), anchor="rs")
    else:
        letters = [r["grade"]["letter"] for r in rows if r.get("grade")]
        if letters:
            best = min(letters, key="SABCDF".index)
            c.text(right, y + 40, "TOP GRADE", "s", 16, MUTED, anchor="rs")
            c.text(right, y + 84, best, "b", 38, GRADE_COLORS.get(best, TEXT), anchor="rs")
    y += 104 + g

    # ---------- table ----------
    c.panel(m, y, iw, panel_h)
    col_grade, col_merits, col_deads, col_healed = m + 440, m + 694, m + 834, m + 984
    bar_x, bar_w = m + 1016, iw - 1016 - 32
    for x, label, anchor in ((m + 150, "LORD", "ls"), (col_grade, "GRADE", "ms"), (col_merits, "MERITS", "rs"),
                             (col_deads, "DEADS", "rs"), (col_healed, "HEALED", "rs"), (bar_x, "DEADS REQ", "ls")):
        c.text(x, y + 30, label, "s", 14, MUTED, anchor=anchor)
    levels = {"good": GREEN, "mid": YELLOW, "bad": RED}
    for i, r in enumerate(rows):
        ry, bar_h = y + 42 + i * rh, rh - 6
        mid, base = ry + bar_h / 2, ry + bar_h / 2 + 8
        grade = r.get("grade")
        col = GRADE_COLORS.get(grade["letter"], MUTED) if grade else MUTED
        # the grade colour fades out before the numbers start, so they stay easy to read
        base_col = _blend(PANEL, (255, 255, 255), 0.025)
        c.rect(m + 12, ry, iw - 24, bar_h, base_col, r=12)
        if grade:
            pw, ph = 540 * S, bar_h * S
            shape = Image.new("L", (pw, ph), 0)
            ImageDraw.Draw(shape).rounded_rectangle([0, 0, pw + 40 * S, ph - 1], 12 * S, fill=255)
            fade = Image.linear_gradient("L").rotate(270).resize((pw, ph)).point(lambda v: int(v * 0.32))
            c.im.paste(col, ((m + 12) * S, ry * S), ImageChops.multiply(shape, fade))
        if r.get("me"):
            c.d.rounded_rectangle([(m + 12) * S, ry * S, (m + iw - 12) * S, (ry + bar_h) * S], 12 * S,
                                  outline=col, width=3)
        medal = _icon(f"medal_{i + 1}", 34) if i < 3 else None
        if medal:
            c.im.paste(medal, (int((m + 46 - 17) * S), int((mid - 17) * S)), medal)
        else:
            c.text(m + 46, base, str(i + 1), "b", 21, MUTED, anchor="ms")
        c.avatar(m + 108, mid, 24 if rh == 74 else 20, r.get("avatar"), str(r["name"]))
        name, size = c.fit(str(r["name"]), "s", 23, 222, 15)
        c.text(m + 150, base, name, "s", size, TEXT, anchor="ls")
        if grade:
            gx, gr = col_grade - 26, 21
            c.d.ellipse([(gx - gr) * S, (mid - gr) * S, (gx + gr) * S, (mid + gr) * S],
                        fill=_blend(PANEL, col, 0.28), outline=col, width=2 * S)
            c.text(gx, mid + 8.5, grade["letter"], "b", 24, col, anchor="ms")
            c.text(gx + 32, base - 1, f"{grade['score']:.0f}", "b", 21, TEXT, anchor="ls")
        else:
            c.text(col_grade, base, "—", "b", 21, MUTED, anchor="ms")
        blank = r.get("no_data")
        small = None if blank else r.get("merits_sub")
        for x, key in ((col_merits, "merits"), (col_deads, "deads"), (col_healed, "healed")):
            up = 8 if small and key == "merits" else 0
            c.text(x, base - up, "—" if blank else _fmt(r.get(key) or 0), "b", 22, MUTED if blank else TEXT, anchor="rs")
        if small:
            c.text(col_merits, base + 13, small, "r", 14, _blend(MUTED, TEXT, 0.35), anchor="rs")
        if r.get("deads_pct") is not None:
            lcol = levels.get(r.get("level"), MUTED)
            c.text(bar_x, mid - 1, f"{min(r['deads_pct'], 9.99) * 100:.0f}%", "b", 19, lcol, anchor="ls")
            c.meter(bar_x, mid + 8, bar_w, 9, r["deads_pct"], lcol)
        else:
            c.text(bar_x, base, "—", "b", 21, MUTED, anchor="ls")
    y += panel_h + g

    # ---------- small print ----------
    x = m + 4
    for letter, floor in (("S", "90+"), ("A", "75+"), ("B", "60+"), ("C", "45+"), ("D", "30+"), ("F", "Below")):
        c.text(x, y + 16, letter, "b", 16, GRADE_COLORS[letter], anchor="ls")
        x += c.text_w(letter, "b", 16) + 6
        c.text(x, y + 16, floor, "r", 16, MUTED, anchor="ls")
        x += c.text_w(floor, "r", 16) + 20
    x = m + iw - 4
    for lcol, label in ((RED, "Far Behind"), (YELLOW, "A Bit Behind"), (GREEN, "On Track For Deads")):
        c.text(x, y + 16, label, "r", 16, MUTED, anchor="rs")
        x -= c.text_w(label, "r", 16) + 18
        c.d.ellipse([x * S, (y + 6) * S, (x + 10) * S, (y + 16) * S], fill=lcol)
        x -= 24
    y += 28
    for line in notes:
        c.text(m + 4, y + 16, line, "r", 16, MUTED, anchor="ls")
        y += 24

    out = io.BytesIO()
    c.finish().save(out, "PNG")
    out.seek(0)
    return out


# ============================================================
# TABLE CARD (e.g. !servertop) - splits into several images when long
# ============================================================
def render_table_pages(d, per_page=25):
    """d: title, subtitle, columns: [(header, 'l'|'r', x_offset_px)], rows: [tuple of strings],
    bar_col (index into row of a numeric string to draw as a bar, optional), accent.
    Returns a list of BytesIO PNGs (one per `per_page` rows)."""
    rows = d["rows"]
    accent = d.get("accent") or BLUE
    pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]
    bar_col = d.get("bar_col")
    nums = []
    if bar_col is not None:
        for r in rows:
            try:
                nums.append(float(str(r[bar_col]).replace(",", "")))
            except Exception:
                nums.append(0.0)
    top = max(nums) if nums else 1.0
    outs = []
    for pi, chunk in enumerate(pages):
        c = _Canvas(300 + len(chunk) * 46 + 200)
        y = PAD
        c.rect(PAD, y, W - 2 * PAD, 96, PANEL)
        c.rect(PAD, y + 20, 5, 56, accent, r=3)
        c.text(PAD + 28, y + 22, d.get("title", ""), "b", 28, TEXT)
        c.text(PAD + 28, y + 62, d.get("subtitle", ""), "r", 15, MUTED)
        if len(pages) > 1:
            pg = f"Page {pi + 1}/{len(pages)}"
            pw = c.text_w(pg, "b", 13) + 28
            c.rect(W - PAD - 28 - pw, y + 34, pw, 28, PANEL2, r=14)
            c.text(W - PAD - 28 - pw / 2, y + 48, pg, "b", 13, TEXT, anchor="mm")
        y += 96 + 16
        rh = 46
        ph = 56 + len(chunk) * rh + 8
        c.rect(PAD, y, W - 2 * PAD, ph, PANEL)
        for header, align, x in d["columns"]:
            c.text(PAD + x, y + 28, header.upper(), "s", 12, MUTED, anchor="lm" if align == "l" else "rm")
        ry = y + 50
        for k, row in enumerate(chunk):
            idx = pi * per_page + k
            if k % 2 == 1:
                c.rect(PAD + 10, ry - 2, W - 2 * PAD - 20, rh - 4, (27, 31, 44), r=10)
            for (header, align, x), cell in zip(d["columns"], row):
                txt = str(cell)
                weight, size, col = ("b", 16, TEXT) if header.lower() in ("name", "alliance") else ("s", 16, TEXT)
                if header.lower() == "rank":
                    col = MUTED
                if align == "l":
                    nm = _fit(c, txt, weight, size, 300) if header.lower() in ("name", "alliance") else (txt, size)
                    c.text(PAD + x, ry + 20, nm[0], weight, nm[1], col, anchor="lm")
                else:
                    c.text(PAD + x, ry + 20, txt, weight, size, col, anchor="rm")
            if bar_col is not None:
                c.bar(PAD + d.get("bar_x", 560), ry + 14, d.get("bar_w", 120), 12, nums[idx] / top if top else 0, accent)
            ry += rh
        y += ph + 16
        if d.get("footer"):
            c.text(PAD + 4, y + 2, d["footer"], "r", 13, MUTED)
            y += 24
        y += 10
        out = io.BytesIO()
        c.finish(max(y, 200)).save(out, "PNG", optimize=True)
        out.seek(0)
        outs.append(out)
    return outs


# ============================================================
# CHART THEME (matplotlib) - same colors and font as the cards
# ============================================================
CHART_PALETTE = [BLUE, ORANGE, GREEN, PURPLE, YELLOW, TEAL, RED, (255, 125, 200), (160, 170, 255)]


def _hex(c):
    return "#%02x%02x%02x" % tuple(c)


def chart_colors():
    return [_hex(c) for c in CHART_PALETTE]


def compact_number(x, _pos=None):
    """1_250_000 -> '1.25M', 3_900_000_000 -> '3.9B' for chart axes."""
    a = abs(x)
    if a >= 1e9:
        return f"{x / 1e9:.1f}".rstrip("0").rstrip(".") + "B"
    if a >= 1e6:
        return f"{x / 1e6:.2f}".rstrip("0").rstrip(".") + "M"
    if a >= 1e3:
        return f"{x / 1e3:.0f}K"
    return f"{x:,.0f}"


def chart_safe(text):
    """Name text for matplotlib: plain letters where possible, and characters the chart fonts lack are dropped
    (matplotlib would draw empty boxes)."""
    chain = _CHAINS["r"][:2]  # Inter + DejaVu are the chart fonts
    out = []
    for ch in unicodedata.normalize("NFKC", str(text)):
        if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue
        if ch == " " or any(ord(ch) in _cmap(fp) for fp in chain):
            out.append(ch)
    return "".join(out).strip() or "?"


def apply_chart_theme():
    """Set matplotlib's look to match the image cards (call before creating a figure)."""
    import matplotlib
    from matplotlib import font_manager
    for w in ("Inter-Regular.otf", "Inter-SemiBold.otf", "Inter-Bold.otf"):
        try:
            font_manager.fontManager.addfont(os.path.join(FONT_DIR, w))
        except Exception:
            pass
    matplotlib.rcParams.update({
        "font.family": ["Inter", "DejaVu Sans"],
        "figure.facecolor": _hex(BG), "savefig.facecolor": _hex(BG),
        "axes.facecolor": _hex(PANEL), "axes.edgecolor": _hex(TRACK), "axes.linewidth": 1.0,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.labelcolor": _hex(MUTED), "axes.titlecolor": _hex(TEXT),
        "axes.prop_cycle": matplotlib.cycler(color=chart_colors()),
        "text.color": _hex(TEXT), "xtick.color": _hex(MUTED), "ytick.color": _hex(MUTED),
        "xtick.labelsize": 10, "ytick.labelsize": 10,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": _hex(TRACK), "grid.alpha": 0.7, "grid.linewidth": 0.8,
        "legend.frameon": True, "legend.facecolor": _hex(PANEL2), "legend.edgecolor": _hex(TRACK),
        "legend.labelcolor": _hex(TEXT), "legend.fontsize": 10,
        "lines.solid_capstyle": "round",
    })
