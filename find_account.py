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
RETRY_AFTER = 4             # seconds before asking for a failed page a second time
MAX_FAILURES = 4            # give up when this many pages fail even after a retry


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


def leaderboard_url(stat, servers=None, lord_id=None):
    # every field the site's own form sends; the empty ones mean "any"
    q = {"ratio_mode": "false", "ratio_stat_1": "", "ratio_stat_2": "", "main_stat": stat,
         "lord_id": "", "operator_lord_id": ">=", "power": "", "operator_power": ">=",
         "town_hall": "", "operator_town_hall": ">=", "faction": "", "alliance_display": "", "alliance": "",
         "kvk_pool": "", "server": "", "operator_server": ">=", "order": "highest", "compare": "false",
         "start_date": "", "end_date": ""}
    if servers:
        q.update(server=",".join(str(n) for n in range(servers[0], servers[1] + 1)), operator_server="=")
    if lord_id:
        q.update(lord_id=lord_id, operator_lord_id="=")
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


def _is_board(page):
    return "global leaderboard results" in page.lower()


def parse_profile(page):
    """{key: int} of the lifetime numbers on a player's page."""
    out = {}
    for key, label, _c in STATS:
        m = re.search(rf'<span class="subtle">\s*{re.escape(label)}\s*</span>\s*<div class="value">([^<]+)</div>', page)
        digits = re.sub(r"[^\d]", "", m.group(1)) if m else ""
        if digits:
            out[key] = int(digits)
    return out


def parse_history(page):
    """{name, names, servers} from a player's page: the site lists both oldest first, ending with the current one.
    None when it isn't a player page."""
    def text(raw):
        return " ".join(_html.unescape(re.sub(r"<[^>]+>", "", raw)).split())

    def items(header_id):
        m = re.search(rf'id="{header_id}"(.*?)(?=class="[^"]*history-dropdown|<script|\Z)', page, re.S)
        found = re.findall(r'<div class="history-item">(.*?)</div>', m.group(1), re.S) if m else []
        return [t for t in map(text, found) if t]

    names, servers = items("nameHistoryDropdownHeader"), items("serverHistoryDropdownHeader")
    title = re.search(r'<h1\b[^>]*\bclass="[^"]*higher-value[^"]*"[^>]*>(.*?)</h1>', page, re.S)
    now = text(title.group(1)) if title else ""
    now = re.sub(r"^\[[^\]]*\]\s*", "", now) or (names[-1] if names else "")
    if not now:
        return None
    if not names or names[-1] != now:
        names.append(now)
    return {"name": now, "names": names, "servers": servers}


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

    def __init__(self, targets, download, pause=PAUSE, max_requests=MAX_REQUESTS, retry_after=RETRY_AFTER):
        self.targets, self.download = targets, download
        self.pause, self.left, self.retry_after = pause, max_requests, retry_after
        self.used = self.failures = self.profile_failures = 0
        self.free_retries = 8
        self.info, self.checked, self.known = {}, {}, {}     # known: {lord_id: {key: value}} seen on leaderboards

    async def _get(self, url, usable=lambda page: True):
        """One page, asked for a second time when it fails: single pages do fail now and then while the rest of
        the site is fine. Raises SiteBusy when the second try fails too."""
        for attempt in (1, 2):
            if self.left <= 0:
                raise OutOfRequests
            if self.used:
                await asyncio.sleep(self.pause if attempt == 1 else self.retry_after)
            if attempt == 1 or self.free_retries <= 0:
                self.left -= 1
            else:
                self.free_retries -= 1      # a hiccup on their side shouldn't cut the search short
            self.used += 1
            try:
                page = await self.download(url)
                if usable(page):
                    return page
                error = SiteBusy("the page came back without its numbers")
            except SiteBusy as e:
                error = e
        self.failures += 1
        raise error

    def _too_many_failures(self):
        return self.failures >= MAX_FAILURES

    async def board(self, key, servers=None):
        old = Finder._pages.get((key, servers))
        if old and time.time() - old[0] < PAGE_MAX_AGE:
            rows = old[1]
        else:
            stat = next(c for k, _l, c in STATS if k == key)
            rows = parse_board(await self._get(leaderboard_url(stat, servers), _is_board))
            if len(Finder._pages) > 300:
                Finder._pages.clear()
            Finder._pages[(key, servers)] = (time.time(), rows)
        for lord_id, value, info in rows:
            self.info[lord_id] = info
            self.known.setdefault(lord_id, {})[key] = value
        return rows

    async def _player_stats(self, lord_id):
        """The player's numbers from their own page. When that page won't load, from the leaderboards instead, and
        at the very least the numbers already seen."""
        if self.profile_failures < 2:       # after two failures, assume player pages are down
            before = self.failures
            try:
                return parse_profile(await self._get(profile_url(lord_id), parse_profile))
            except SiteBusy:
                self.profile_failures += 1
                if self.profile_failures == 2:
                    self.left += 15         # checking through the leaderboards takes more requests
                self.failures = before      # the leaderboards may be fine
        stats = dict(self.known.get(lord_id, {}))
        for key, t in self.targets.items():
            if key in stats or self._too_many_failures():
                continue
            try:
                stat = next(c for k, _l, c in STATS if k == key)
                rows = parse_board(await self._get(leaderboard_url(stat, lord_id=lord_id), _is_board))
            except (SiteBusy, OutOfRequests):
                continue
            stats.update({key: v for i, v, _info in rows if i == lord_id})
            if key in stats and not t.fits(stats[key]):
                break                       # not this player: don't spend more requests on them
        return stats

    async def check(self, lord_id):
        """Open the player's page and compare every number. Returns the result when it's a sure match."""
        if lord_id not in self.checked:
            stats = await self._player_stats(lord_id)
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
            try:
                rows = await self.board(key, (a, b))
            except SiteBusy:
                if self._too_many_failures():
                    raise
                if b > a:           # a smaller group is easier for the site
                    todo += [(a, (a + b) // 2), ((a + b) // 2 + 1, b)]
                continue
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
        except SiteBusy:
            if not any(r["level"] != "weak" for r in self.checked.values()):
                raise
        others = sorted((r for r in self.checked.values() if r is not hit and r["level"] != "weak"),
                        key=lambda r: (r["level"] != "likely", -len(r["exact"]), r["distance"]))
        return {"hit": hit, "others": others[:3], "too_small": too_small, "used": self.used}

    async def _run(self):
        found, spread = {}, {}
        for key, t in self.targets.items():
            try:
                rows = await self.board(key)
            except SiteBusy:
                if self._too_many_failures() or self.failures == len(self.targets):
                    raise
                continue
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
