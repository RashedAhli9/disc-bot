"""!find: work out whose account a screenshot shows, using the public leaderboards on callofstats.com.

The site can't be searched by "victories = 232,970", but its leaderboards can be sorted by any stat and limited to
a list of servers, 100 players at a time. So: look at the worldwide top 100s first, and when the account is smaller
than that, split the servers into groups small enough for it to show up. Every hit is then checked against the
player's own page. Lifetime counters only go up, so an older screenshot shows slightly lower numbers than today.

Requests go out one at a time with a pause and a hard limit: the site starts failing when it's asked too fast.
No Discord or login code in here; the caller passes in a function that downloads a page."""
import asyncio
import html as _html
import re
import time
import urllib.parse

# our key, name on the profile page, main_stat name on the leaderboard. Best clues first.
STATS = (
    ("highest_power", "Highest Power", "highest_power"),
    ("units_killed", "Units Killed", "units_killed"),
    ("units_dead", "Units Dead", "units_dead"),
    ("city_sieges", "City Sieges", "city_sieges"),
    ("times_scouted", "Times Scouted", "times_scouted"),
    ("victories", "Victories", "victories"),
    ("defeats", "Defeats", "defeats"),
    ("units_healed", "Units Healed", "units_healed"),
)
LABELS = {k: label for k, label, _c in STATS}
LAST_SERVER = 1200          # a bit past the newest server
BELOW, ABOVE = 0.985, 1.15  # today's number may be this much lower / higher than the screenshot's
MAX_REQUESTS = 45
MAX_SPREAD = 2500           # more players than this above the account = too small to search for
PAUSE = 0.8
PAGE_MAX_AGE = 12 * 3600


class SiteBusy(Exception):
    """Call of Stats is down or asking us to slow down."""


class OutOfRequests(Exception):
    pass


class Target:
    """One number from the screenshot. '238,469,399' is exact, '122.8m' is rounded, and '56?,509,416' has
    covered digits. lo..hi is every value it could stand for."""

    def __init__(self, text):
        self.text = str(text).strip()
        t = self.text.lower().replace(",", "").replace(" ", "").lstrip("+")
        self.pattern = None
        short = re.fullmatch(r"(\d+)(?:\.(\d+))?([kmb])", t)
        if short:
            unit = {"k": 10 ** 3, "m": 10 ** 6, "b": 10 ** 9}[short[3]]
            half = unit / 10 ** len(short[2] or "") / 2
            value = float(f"{short[1]}.{short[2] or 0}") * unit
            self.lo, self.hi = int(value - half), int(value + half)
        elif re.fullmatch(r"\d[\d?]*", t):
            self.lo, self.hi = int(t.replace("?", "0")), int(t.replace("?", "9"))
            if len(t) - t.count("?") >= 4:       # small numbers match by accident
                self.pattern = t.replace("?", r"\d")
        else:
            raise ValueError(f"not a number: {text!r}")
        if self.lo <= 0 or self.hi > self.lo * 1.5:
            raise ValueError(f"not enough digits: {text!r}")

    def exact(self, value):
        return bool(self.pattern and re.fullmatch(self.pattern, str(value)))

    def fits(self, value):
        return self.lo * BELOW <= value <= self.hi * ABOVE

    def distance(self, value):
        """0 when the value could be the one shown, otherwise how far off it is (0.02 = 2%)."""
        if value < self.lo:
            return (self.lo - value) / self.lo
        return max(0, value - self.hi) / self.hi


def read_targets(numbers):
    """{'units_killed': '1,662,013,973', ...} -> {key: Target}, leaving out anything unusable."""
    out = {}
    for key, _label, _c in STATS:
        if (numbers or {}).get(key):
            try:
                out[key] = Target(numbers[key])
            except ValueError:
                pass
    return out


def leaderboard_url(stat, servers=None):
    # every field the site's own form sends; the empty ones mean "any"
    q = {"ratio_mode": "false", "ratio_stat_1": "", "ratio_stat_2": "", "main_stat": stat,
         "lord_id": "", "operator_lord_id": ">=", "power": "", "operator_power": ">=",
         "town_hall": "", "operator_town_hall": ">=", "faction": "", "alliance_display": "", "alliance": "",
         "kvk_pool": "", "server": "", "operator_server": ">=", "order": "highest", "compare": "false",
         "start_date": "", "end_date": ""}
    if servers:
        q.update(server=",".join(str(n) for n in range(servers[0], servers[1] + 1)), operator_server="=")
    return "https://callofstats.com/global_leaderboard/results?" + urllib.parse.urlencode(q)


def profile_url(lord_id):
    return f"https://callofstats.com/lord/{lord_id}"


def parse_board(page):
    """[(lord_id, value)] in page order. Chinese '(cn)' servers are skipped."""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [_html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) < 6 or not cells[1].isdigit():
            continue
        value = re.sub(r"[^\d]", "", cells[5])
        if value:
            rows.append((cells[1], int(value), {"name": cells[2], "server": cells[3].lstrip("#").strip(),
                                                "alliance": cells[4]}))
    return rows


def parse_profile(page):
    """{key: int} of the lifetime numbers on a player's page."""
    out = {}
    for key, label, _c in STATS:
        m = re.search(rf'<span class="subtle">\s*{re.escape(label)}\s*</span>\s*<div class="value">([^<]+)</div>', page)
        digits = re.sub(r"[^\d]", "", m.group(1)) if m else ""
        if digits:
            out[key] = int(digits)
    return out


def judge(targets, stats):
    """Compare a player's page with the screenshot -> {exact, near, off, distance, level}.
    level: 'sure', 'likely' or 'weak'."""
    exact, near, off, dist = [], [], [], 0.0
    for key, t in targets.items():
        v = stats.get(key)
        if v is None:
            continue
        (exact if t.exact(v) else near if t.fits(v) else off).append(key)
        dist += min(1.0, t.distance(v))
    seen = len(exact) + len(near) + len(off)
    avg = dist / seen if seen else 1.0
    if len(exact) >= 2 and len(exact) >= len(off):
        level = "sure"
    elif not off and ((exact and len(near) >= 1) or (len(near) >= 4 and avg < 0.03)):
        level = "sure"
    elif not off and len(exact) + len(near) >= 2 or exact:
        level = "likely"
    else:
        level = "weak"
    return {"exact": exact, "near": near, "off": off, "distance": avg, "level": level}


class Finder:
    _pages = {}      # (stat, servers) -> (time, rows); shared, so looking up several accounts gets quicker

    def __init__(self, targets, download, pause=PAUSE, max_requests=MAX_REQUESTS):
        self.targets, self.download = targets, download
        self.pause, self.left = pause, max_requests
        self.used = 0
        self.info, self.checked = {}, {}

    async def _get(self, url):
        if self.left <= 0:
            raise OutOfRequests
        if self.used:
            await asyncio.sleep(self.pause)
        self.left -= 1
        self.used += 1
        return await self.download(url)

    async def board(self, key, servers=None):
        old = Finder._pages.get((key, servers))
        if old and time.time() - old[0] < PAGE_MAX_AGE:
            rows = old[1]
        else:
            stat = next(c for k, _l, c in STATS if k == key)
            page = await self._get(leaderboard_url(stat, servers))
            rows = parse_board(page)
            if not rows and "global leaderboard results" not in page.lower():
                raise SiteBusy("the leaderboard didn't load")
            if len(Finder._pages) > 300:
                Finder._pages.clear()
            Finder._pages[(key, servers)] = (time.time(), rows)
        self.info.update({r[0]: r[2] for r in rows})
        return rows

    async def check(self, lord_id):
        """Open the player's page and compare every number. Returns the result when it's a sure match."""
        if lord_id not in self.checked:
            stats = parse_profile(await self._get(profile_url(lord_id)))
            self.checked[lord_id] = {"id": lord_id, "stats": stats, **self.info.get(lord_id, {}),
                                     **judge(self.targets, stats)}
        r = self.checked[lord_id]
        return r if r["level"] == "sure" else None

    async def _check_exact(self, key, rows):
        for lord_id, value, _i in rows:
            if self.targets[key].exact(value) and not self._is_cn(lord_id):
                hit = await self.check(lord_id)
                if hit:
                    return hit
        return None

    def _is_cn(self, lord_id):
        return "cn" in str(self.info.get(lord_id, {}).get("server", "")).lower()

    async def _check_best(self, found, most):
        """found: {lord_id: {key: value}}. Open the most promising pages first."""
        def order(item):
            lord_id, vals = item
            return -len(vals), sum(self.targets[k].distance(v) for k, v in vals.items()) / len(vals)
        for lord_id, _v in sorted(found.items(), key=order)[:most]:
            if not self._is_cn(lord_id):
                hit = await self.check(lord_id)
                if hit:
                    return hit
        return None

    @staticmethod
    def _players_above(rows, value):
        """Rough number of players worldwide above `value`, from how fast the top 100 falls off."""
        import math
        v20, v100 = rows[19][1], rows[-1][1]
        slope = math.log(100 / 20) / max(0.05, math.log(v20 / v100))
        return 100 * (v100 / value) ** min(slope, 8)

    async def _sweep(self, key, groups):
        """All players near the target, by splitting the servers into groups. Returns (hit, {lord_id: value})."""
        t, near = self.targets[key], {}
        size = LAST_SERVER / groups
        todo = [(int(i * size) + 1, int((i + 1) * size)) for i in range(groups)]
        while todo:
            a, b = todo.pop(0)
            rows = await self.board(key, (a, b))
            hit = await self._check_exact(key, rows)
            if hit:
                return hit, near
            near.update({r[0]: r[1] for r in rows if t.fits(r[1])})
            if len(rows) >= 100 and rows[-1][1] > t.lo * BELOW and b > a:
                mid = (a + b) // 2
                todo += [(a, mid), (mid + 1, b)]
        return None, near

    async def run(self):
        """{hit: result|None, others: [results, best first], too_small: bool, used: int}"""
        too_small, hit = False, None
        try:
            hit, too_small = await self._run()
        except OutOfRequests:
            pass
        others = sorted((r for r in self.checked.values() if r is not hit and r["level"] != "weak"),
                        key=lambda r: (r["level"] != "likely", -len(r["exact"]), r["distance"]))
        return {"hit": hit, "others": others[:3], "too_small": too_small, "used": self.used}

    async def _run(self):
        found, spread = {}, {}
        for key, t in self.targets.items():
            rows = await self.board(key)
            hit = await self._check_exact(key, rows)
            if hit:
                return hit, False
            for lord_id, value, _i in rows:
                if t.fits(value):
                    found.setdefault(lord_id, {})[key] = value
            if len(rows) >= 100 and rows[-1][1] > t.lo * BELOW:     # the account can be below this top 100
                spread[key] = self._players_above(rows, t.lo * BELOW)
        hit = await self._check_best({i: v for i, v in found.items() if len(v) >= min(2, len(self.targets))}, 5)
        if hit:
            return hit, False
        easiest = sorted(spread, key=spread.get)
        if not easiest:
            return None, False
        if spread[easiest[0]] > MAX_SPREAD:
            return None, True
        both = {}
        for key in easiest[:2]:
            hit, near = await self._sweep(key, min(24, max(2, round(spread[key] / 55))))
            if hit:
                return hit, False
            for lord_id, value in near.items():
                both.setdefault(lord_id, {})[key] = value
            hit = await self._check_best(both, 6)
            if hit:
                return hit, False
        return None, False
