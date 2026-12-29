"""Run: python3 tests/test_parsers.py   (also run by tools/check.py)
Synthetic samples, so no network or real data is needed. If Call of Stats changes its layout, update the
sample here to match the new layout and make the parser pass again BEFORE pushing."""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("PORT", "0")
os.environ.setdefault("DISCORD_BOT_TOKEN", "")

import openpyxl  # noqa: E402
import bot  # noqa: E402


def make_xlsx(headers, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


NEW_HEADERS = ["Character ID", "Character Name", "Current Power", "Historical Highest Power", "Total Merits",
               "Gathering", "Infantry Merits", "Cavalry Merits", "Marksman Merits", "Magic Merits", "Other Merits",
               "T4 Deaths", "T5 Deaths", "T4 Severely Wounded", "T5 Severely Wounded", "Enemy Merits",
               "T4 Healed", "T5 Healed"]
OLD_HEADERS = ["Character ID", "Character Name", "Current Power", "Historical Highest Power", "Total Merits",
               "Gathering", "Infantry Merits", "Cavalry Merits", "Marksman Merits", "Magic Merits", "Other Merits",
               "Deaths (T4/T5)", "Healing (T4/T5)"]


class ServerExcel(unittest.TestCase):
    def test_new_format_sums_split_columns(self):
        data = make_xlsx(NEW_HEADERS, [[111, "Rekz", 198_000_000, 204_150_040, 7_396_977, 5, 430_386, 6_241_626, 1, 2, 3,
                                        10_000, 20_000, 1, 2, 99, 400_000, 1_299_795]])
        rows, err = bot.parse_server_excel(data)
        self.assertIsNone(err)
        r = rows[0]
        self.assertEqual(r["account_id"], "111")
        self.assertEqual(r["current_power"], 198_000_000)
        self.assertEqual(r["highest_power"], 204_150_040)
        self.assertEqual(r["deaths"], 30_000)           # T4 + T5
        self.assertEqual(r["healing"], 1_699_795)       # T4 + T5 healed
        self.assertEqual(r["t5_healed"], 1_299_795)
        self.assertEqual(r["infantry_merits"], 430_386)
        self.assertEqual(r["cavalry_merits"], 6_241_626)

    def test_old_combined_format(self):
        data = make_xlsx(OLD_HEADERS, [[222, "Gato", 1, 2, 3, 4, 5, 6, 7, 8, 9, 78_261, 1_699_795]])
        rows, err = bot.parse_server_excel(data)
        self.assertIsNone(err)
        self.assertEqual(rows[0]["deaths"], 78_261)
        self.assertEqual(rows[0]["healing"], 1_699_795)

    def test_text_numbers_and_blank_rows(self):
        data = make_xlsx(NEW_HEADERS, [[333, "Havi", "1,234", "+5,678", "9,000", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                                       [None] * 18])
        rows, err = bot.parse_server_excel(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["current_power"], 1234)
        self.assertEqual(rows[0]["highest_power"], 5678)

    def test_missing_required_columns_is_an_error(self):
        data = make_xlsx(["Foo", "Bar"], [[1, 2]])
        rows, err = bot.parse_server_excel(data)
        self.assertIsNone(rows)
        self.assertIn("required columns", err)

    def test_garbage_file_is_an_error_not_a_crash(self):
        rows, err = bot.parse_server_excel(b"not an excel file")
        self.assertIsNone(rows)
        self.assertTrue(err)


class Filenames(unittest.TestCase):
    def test_full_name(self):
        self.assertEqual(bot.parse_server_filename("698_2026-07-02_2026-07-13.xlsx"), (698, "2026-07-02", "2026-07-13"))

    def test_server_only(self):
        self.assertEqual(bot.parse_server_filename("698.xlsx"), (698, None, None))

    def test_no_number(self):
        self.assertEqual(bot.parse_server_filename("stats.xlsx"), (None, None, None))


class StatNumbers(unittest.TestCase):
    def test_parse_stat_str(self):
        self.assertEqual(bot._parse_stat_str("+1,234"), 1234)
        self.assertEqual(bot._parse_stat_str(None), 0)
        self.assertEqual(bot._parse_stat_str(55), 55)
        self.assertEqual(bot._parse_stat_str("junk"), 0)

    def test_deads_tiers(self):
        self.assertEqual(bot._parse_deads_tiers("100:1.5,150:3.5,200:5"), [(100.0, 1.5), (150.0, 3.5), (200.0, 5.0)])
        with self.assertRaises(Exception):
            bot._parse_deads_tiers("garbage")


PROFILE_HTML = """
<html><head><title>Lord Profile — Rekz | Call of Stats</title></head><body>
<h1 class="higher-value">
  Rekz
</h1><h2 class="higher-value">[MFD]</h2>
<span class="subtle">Highest Power</span>
<div class="value">+0</div>
<span class="subtle">Merits</span> <div class="value">+7,396,977</div>
<span class="subtle">Units Killed</span><div class="value">+16,312,673</div>
<span class="subtle">Units Dead</span><div class="value">+78,261</div>
</body></html>
"""


class ProfileHtml(unittest.TestCase):
    def test_core_fields(self):
        s = bot.parse_stats(PROFILE_HTML)
        self.assertEqual(s["lord_name"], "Rekz")
        self.assertEqual(s["alliance_tag"], "[MFD]")
        self.assertEqual(s["merits"], "+7,396,977")
        self.assertEqual(s["kills_gain"], "+16,312,673")
        self.assertEqual(s["deads_gain"], "+78,261")

    def test_name_falls_back_to_title(self):
        s = bot.parse_stats(PROFILE_HTML.replace('<h1 class="higher-value">\n  Rekz\n</h1>', ""))
        self.assertEqual(s["lord_name"], "Rekz")

    def test_empty_page_does_not_crash(self):
        s = bot.parse_stats("<html></html>")
        self.assertIsNone(s["merits"])


class Plumbing(unittest.TestCase):
    def test_db_connect_uses_wal(self):
        conn = bot.db_connect(bot.DB)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        conn.close()
        self.assertEqual(mode.lower(), "wal")

    def test_card_names_with_special_characters_render(self):
        import card_render
        png = card_render.render_leaderboard_card({
            "title": "t", "subtitle": "s", "accent": card_render.RED,
            "rows": [{"name": "꧁༒☬DRAKKEN☬༒꧂", "val": 5}, {"name": "龍王", "val": 3}, {"name": "​", "val": 1}]})
        self.assertGreater(len(png.read()), 1000)


class StaleAlerts(unittest.TestCase):
    def test_old_upload_is_flagged(self):
        from datetime import datetime, timedelta
        conn = bot.db_connect(bot.DB)
        rows = [{"account_id": "9", "lord_name": "T", "current_power": 1, "highest_power": 1, "deaths": 0,
                 "total_merits": 0, "gathering": 0, "infantry_merits": 0, "cavalry_merits": 0, "marksman_merits": 0,
                 "mage_merits": 0, "other_merits": 0, "healing": 0}]
        conn.close()
        bot.db_replace_server_lord_stats(999, rows, "2026-01-01", "2026-01-02")
        try:
            problems = dict(bot.stale_problems(datetime.utcnow() + timedelta(days=30)))
            self.assertIn("upload", problems)
            fresh = dict(bot.stale_problems(datetime.utcnow()))
            self.assertNotIn("upload", fresh)
        finally:
            c = bot.db_connect(bot.DB)
            c.execute("DELETE FROM server_lord_stats WHERE server_num = 999")
            c.commit()
            c.close()

    def test_alert_cooldown(self):
        from datetime import datetime, timedelta
        now = datetime.utcnow()
        bot._STALE_ALERT.pop("x", None)
        self.assertTrue(bot._stale_should_alert("x", now))
        bot._STALE_ALERT["x"] = now
        self.assertFalse(bot._stale_should_alert("x", now + timedelta(hours=1)))
        self.assertTrue(bot._stale_should_alert("x", now + timedelta(hours=25)))


class RankArrows(unittest.TestCase):
    def _rows(self, merits):
        base = {"current_power": 1, "highest_power": 1, "deaths": 0, "gathering": 0, "infantry_merits": 0,
                "cavalry_merits": 0, "marksman_merits": 0, "mage_merits": 0, "other_merits": 0, "healing": 0}
        return [dict(base, account_id=a, lord_name=a, total_merits=m) for a, m in merits.items()]

    def test_arrows_follow_rank_changes(self):
        try:
            bot.db_replace_server_lord_stats(998, self._rows({"a": 30, "b": 20, "c": 10}), "2026-01-01", "2026-01-05")
            # same end date re-upload must NOT wipe/overwrite the snapshot logic
            bot.db_replace_server_lord_stats(998, self._rows({"a": 30, "b": 20, "c": 10}), "2026-01-01", "2026-01-05")
            self.assertEqual(bot.db_get_prev_ranks(998, "total_merits"), {})
            # next day: c overtakes everyone
            bot.db_replace_server_lord_stats(998, self._rows({"a": 40, "b": 30, "c": 90}), "2026-01-01", "2026-01-06")
            prev = bot.db_get_prev_ranks(998, "total_merits")
            self.assertEqual(prev, {"a": 1, "b": 2, "c": 3})
            scored = [{"aid": "c", "val": 90}, {"aid": "a", "val": 40}, {"aid": "b", "val": 30}]
            bot.add_rank_deltas(scored, prev)
            self.assertEqual([r["delta"] for r in scored], [2, -1, -1])
            # accounts without a previous rank get no arrow
            scored2 = [{"aid": "new", "val": 5}, {"aid": "a", "val": 4}, {"aid": "b", "val": 3}]
            bot.add_rank_deltas(scored2, prev)
            self.assertNotIn("delta", scored2[0])
        finally:
            c = bot.db_connect(bot.DB)
            c.execute("DELETE FROM server_lord_stats WHERE server_num = 998")
            c.execute("DELETE FROM server_rank_prev WHERE server_num = 998")
            c.commit()
            c.close()


class Grades(unittest.TestCase):
    def test_grade_from_pace_and_benchmark(self):
        import asyncio
        rows = [{"val": v} for v in range(30, 0, -1)]          # 30 lords, #25 cutoff = 6 (% of power)
        async def fake_bench(force=False):
            return {"deads": {"rows": rows}, "merits": {"rows": rows}}
        old = bot.cos_bench_refresh
        bot.cos_bench_refresh = fake_bench
        try:
            hp = 100_000_000
            top = asyncio.run(bot.member_grade(10_000_000, 10_000_000, hp, {"pace": 120}))   # 10% >= cutoff, pace capped 100
            self.assertEqual(top["letter"], "S")
            zero = asyncio.run(bot.member_grade(0, 0, hp, {"pace": 0}))
            self.assertEqual(zero["letter"], "F")
            neg = asyncio.run(bot.member_grade(-5, -5, hp, {"pace": 0}))      # negative numbers must not crash or score up
            self.assertEqual(neg["letter"], "F")
            self.assertIsNone(asyncio.run(bot.member_grade(1, 1, None, None)))
        finally:
            bot.cos_bench_refresh = old


class AskCardTools(unittest.TestCase):
    """The new !ask tools post images through ctx.send (or refuse politely)."""

    def _ctx(self, user_id=1):
        class A:
            id = user_id
            display_name = "T"
            roles = []
        class Ch:
            id = 5
            async def send(self, *a, **k):
                sent.append((a, k))
        class Ctx:
            author = A()
            channel = Ch()
            guild = None
            async def send(self, *a, **k):
                sent.append((a, k))
        sent = []
        c = Ctx()
        c.sent = sent
        return c

    def test_help_posts_an_image(self):
        import asyncio
        ctx = self._ctx(bot.OWNER_ID)
        rendered, _ = asyncio.run(bot._ask_execute_tool_inner(ctx, "show_help", {}))
        self.assertTrue(rendered)
        self.assertTrue(ctx.sent and "files" in ctx.sent[0][1])

    def test_events_card_refuses_non_admins(self):
        import asyncio
        ctx = self._ctx(123456789)
        rendered, msg = asyncio.run(bot._ask_execute_tool_inner(ctx, "show_events_card", {}))
        self.assertFalse(rendered)
        self.assertIn("bot admins", msg)

    def test_every_new_tool_is_defined_and_dispatched(self):
        names = {t["name"] for t in bot.ASK_TOOLS}
        for n in ("show_scoreboard", "show_benchmark", "show_server_top", "show_events_card", "show_help"):
            self.assertIn(n, names)



class AskUpgrades(unittest.TestCase):
    def test_numbers_verified(self):
        src = ["Rekz power 198,000,000 merits 7,396,977 deaths 120,000"]
        self.assertEqual(bot.ask_unverified_numbers("Rekz has 198M power and 7,396,977 merits", src), [])
        self.assertEqual(bot.ask_unverified_numbers("Merits plus deaths is 7,516,977", src), [])  # sum is fine
        self.assertEqual(bot.ask_unverified_numbers("He has 250M power", src), ["250,000,000"])
        self.assertEqual(bot.ask_unverified_numbers("Season 2026, rank 3, <t:1790000000:R>", src), [])

    def test_cos_bench_servers_setting(self):
        bot.reset_setting("cos_bench_servers")
        self.assertEqual(bot.cos_bench_servers_url_part(), "221%2C249%2C283%2C357%2C375%2C509%2C701")
        bot.set_setting("cos_bench_servers", "9,8,7")
        self.assertEqual(bot.cos_bench_servers_url_part(), "9%2C8%2C7")
        bot.reset_setting("cos_bench_servers")

    def test_merits_not_reset(self):
        self.assertTrue(bot.merits_not_reset({"merits": "+16,469,020", "deads_gain": "+0", "kills_gain": "0", "healed_gain": "+0"}))
        self.assertFalse(bot.merits_not_reset({"merits": "+8,175,719", "deads_gain": "+120,000", "kills_gain": "+5", "healed_gain": "+0"}))
        self.assertFalse(bot.merits_not_reset({"merits": "+0"}))

    def test_auto_fetch_needs_credentials(self):
        import asyncio
        os.environ.pop("FARLIGHT_EMAIL", None)
        os.environ.pop("FARLIGHT_PASSWORD", None)
        with self.assertRaises(RuntimeError):
            asyncio.run(bot.auto_fetch_server_excel())
        self.assertIn("auto_server_fetch", bot.SETTINGS_SCHEMA)

    def test_next_repeat(self):
        from datetime import datetime
        now = datetime(2026, 10, 24, 12, 0)
        self.assertEqual(bot.next_repeat(datetime(2026, 10, 19, 5, 0), "weekly", now), datetime(2026, 10, 26, 5, 0))
        self.assertEqual(bot.next_repeat(datetime(2026, 10, 24, 5, 0), "daily", now), datetime(2026, 10, 25, 5, 0))
        self.assertEqual(bot.next_repeat(datetime(2026, 12, 31, 5, 0), "monthly", datetime(2026, 12, 31, 6, 0)).month, 1)

    def test_memory_and_notes_persist(self):
        ch = 987654321
        bot._ask_clear_history(ch)
        for i in range(5):
            bot._ask_save_turn(ch, f"q{i}", f"a{i}")
        h = bot._ask_get_history(ch)
        self.assertEqual(len(h), 6)
        self.assertEqual(h[0], {"role": "user", "content": "q2"})
        bot._ask_clear_history(ch)
        self.assertEqual(bot._ask_get_history(ch), [])
        bot.ask_notes_clear(5)
        bot.ask_note_add(5, "keep it short")
        self.assertEqual(bot.ask_notes_get(5), ["keep it short"])
        bot.ask_notes_clear(5)

    def test_model_pick_and_tools(self):
        self.assertEqual(bot._ask_pick_model("rate rekz please"), bot.ASK_DEEP_MODEL)
        self.assertEqual(bot._ask_pick_model("delete the rating event"), bot.ASK_MAIN_MODEL)
        names = {t["name"] for t in bot.ASK_TOOLS}
        self.assertTrue({"save_note", "forget_notes"} <= names)
        sb = next(t for t in bot.ASK_TOOLS if t["name"] == "show_scoreboard")
        self.assertIn("repeat", sb["input_schema"]["properties"])
        self.assertIn("scheduled_time", sb["input_schema"]["properties"])


class SplitStatsRoundTrip(unittest.TestCase):
    """Enemy Merits and the T4/T5 split must survive parse -> save -> read (!progress reads the DB first)."""
    HTML = "<title>Lord Profile \u2014 Test | Call of Stats</title>" + "".join(
        f'<span class="subtle">{lab}</span>\n   <div class="value">{val}</div>' for lab, val in [
            ("Merits", "+3,000"), ("Units Dead", "+50"), ("Enemy Merits", "+2,000"),
            ("T4 Units Dead", "+0"), ("T5 Units Dead", "+50"),
            ("T4 Resource Healed", "+100"), ("T5 Resource Healed", "+600")])
    WANT = {"enemy_merits": "+2,000", "t4_dead": "+0", "t5_dead": "+50", "t4_healed": "+100", "t5_healed": "+600",
            "t45_healed": "+700", "t45_dead": "+50"}

    def test_round_trip(self):
        import tempfile
        old = bot.DB_PROGRESS
        with tempfile.TemporaryDirectory() as tmp:
            bot.DB_PROGRESS = os.path.join(tmp, "p.db")
            try:
                bot.init_db_progress()
                bot.migrate_db_progress()
                # an older row without the split, as saved before the fix
                self.assertTrue(bot.db_save_season_progress(1, "9", "Test", {"merits": "+3,000"}, "2026-12-25"))
                self.assertIsNone(bot.db_get_season_progress(1, "9", "2026-12-25")["t4_dead"])
                stats = bot.parse_stats(self.HTML)
                self.assertTrue(bot.db_save_season_progress(1, "9", "Test", stats, "2026-12-25"))
                got = bot.db_get_season_progress(1, "9", "2026-12-25")
                self.assertEqual({k: got[k] for k in self.WANT}, self.WANT)
            finally:
                bot.DB_PROGRESS = old


class ProgressCard(unittest.TestCase):
    @staticmethod
    def page(url, cls='alt="PFP"', suffix=""):
        import base64
        b = base64.urlsafe_b64encode(url.encode()).decode()
        return f'<img src="/image-proxy/{b}{suffix}" class="profile-picture" {cls}>'

    def test_avatar_is_the_lords_not_the_logged_in_users(self):
        mine = self.page("https://oss-resource.farlightgames.com/me.jpg", 'alt="Profile Picture"', "?user_pfp=1")
        lord = self.page("https://oss-resource.farlightgames.com/lord.jpg")
        self.assertEqual(bot.parse_avatar_url(mine + lord), "https://oss-resource.farlightgames.com/lord.jpg")
        self.assertIsNone(bot.parse_avatar_url(mine))

    def test_avatar_only_from_the_game_host(self):
        for url in ("https://evil.example/a.jpg", "http://oss-resource.farlightgames.com/a.jpg",
                    "https://farlightgames.com.evil.example/a.jpg", "https://notfarlightgames.com/a.jpg"):
            self.assertIsNone(bot.parse_avatar_url(self.page(url)), url)
        self.assertIsNone(bot.parse_avatar_url(None))

    def test_white_bars_are_trimmed_per_side(self):
        import card_render as cr
        from PIL import Image, ImageDraw
        for box in ((28, 28, 192, 192), (40, 0, 180, 220), (0, 35, 220, 185), (30, 25, 190, 220), (24, 0, 220, 220),
                    (50, 10, 165, 220)):
            for ink in ((40, 20, 90), (5, 5, 5), (240, 180, 200)):
                im = Image.new("RGB", (220, 220), "white")
                im.paste(ink, box)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=75)
                out = cr._trim_white_frame(Image.open(buf))
                w, h = out.size
                edges = [out.getpixel(p) for p in ((0, h // 2), (w - 1, h // 2), (w // 2, 0), (w // 2, h - 1))]
                for e in edges:
                    self.assertLess(max(abs(e[k] - ink[k]) for k in range(3)), 40, (box, ink, edges))
                self.assertGreater(w * h, 0.8 * (box[2] - box[0]) * (box[3] - box[1]), (box, ink))
        plain = Image.new("RGB", (220, 220), (40, 20, 90))
        self.assertEqual(cr._trim_white_frame(plain).size, (220, 220))
        logo = Image.new("RGB", (220, 220), "white")
        ImageDraw.Draw(logo).ellipse((40, 40, 180, 180), fill=(200, 0, 0))
        self.assertEqual(cr._trim_white_frame(logo).size, (220, 220))
        self.assertEqual(cr._trim_white_frame(Image.new("RGB", (220, 220), "white")).size, (220, 220))

    def test_deads_chart_handles_odd_day_lists(self):
        import card_render as cr
        dr = {"deaths": 5, "required": 10, "level": "mid", "done": False}
        for days in (None, [], [("2026-12-25", 1)], [("2026-12-24", 3), ("2026-12-25", 3)], [("bad", 1), ("2026-12-25", 2)],
                     [("2026-12-28", 0), ("2027-01-03", 9)]):
            png = cr.render_progress_card(dict(name="N", season="s", start="2026-12-11", end="2026-12-25", deads_req=dr,
                                               deads_days=days))
            self.assertTrue(png.read(8).startswith(b"\x89PNG"), days)

    def test_card_draws_with_missing_and_extreme_values(self):
        import card_render as cr
        for extra in ({}, {"avatar": b"not a picture"}, {"grade": {"letter": "S", "score": 95}, "single_day": True},
                      {"merits": "+0", "enemy_merits": "+0", "power": 10, "power_now": 12},
                      {"deads_req": {"deaths": 5, "required": 0, "level": "bad", "done": True}},
                      {"troops": [("Infantry", 5, 1)] * 4, "others": [("Other", 9, 2)], "tag": "[T]" * 40}):
            png = cr.render_progress_card(dict(name="N", season="s", start="2026-01-01", end="2026-01-09", **extra))
            self.assertTrue(png.read(8).startswith(b"\x89PNG"), extra)


class LeaderboardCards(unittest.TestCase):
    def test_every_size_draws(self):
        import card_render as cr
        for layout in ("top", "stop"):
            for n in (1, 2, 3, 25, 50):
                rows = [dict(name="Name " * 12, val=max(0, 10 ** 10 - i * 10 ** 9), delta=i - 2, level="mid", me=i == 1,
                             sub="T4 1  \u00b7  T5 2", avatar=b"junk") for i in range(n)]
                png = cr.render_leaderboard_card(dict(layout=layout, title="T", subtitle="S", rows=rows, group=True,
                                                      legend=True, me_row=dict(rank=300, val=5), footer="word " * 80))
                self.assertTrue(png.read(8).startswith(b"\x89PNG"), (layout, n))

    def test_board_date_ignores_inactive_players(self):
        active, idle = {"lord_name": "A", "merits": "+5"}, {"merits": "+0"}
        got = bot.latest_end_date([(active, "2026-12-25"), ValueError("x"), None, (None, "2026-12-25"), (active, "2026-12-24"),
                                   (idle, "2026-12-21")], "2026-12-20")
        self.assertEqual(got, "2026-12-25")
        self.assertEqual(bot.latest_end_date([], "2026-12-20"), "2026-12-20")

    def test_small_texts(self):
        stats = {"merits": "+1,000", "enemy_merits": "+972", "t4_dead": "+0", "t5_dead": "+52,358"}
        self.assertEqual(bot.real_merits_text(stats, "2026-12-11"), "97.2% Real Merits")
        self.assertEqual(bot.tier_split_text(stats, "dead", "2026-12-11"), "T4 0  \u00b7  T5 52,358")
        self.assertIsNone(bot.tier_split_text(stats, "healed", "2026-12-11"))
        self.assertIsNone(bot.real_merits_text(stats, "2026-01-01"))   # before COS tracked enemy merits

    def test_merits_rank_by_enemy_merits(self):
        trader, fighter = {"merits": "+9,000", "enemy_merits": "+1,000"}, {"merits": "+5,000", "enemy_merits": "+5,000"}
        self.assertLess(bot.ranked_merits(trader, "2026-12-11"), bot.ranked_merits(fighter, "2026-12-11"))
        self.assertEqual(bot.ranked_merits(trader, "2026-01-01"), 9000)
        self.assertEqual(bot.ranked_merits({"merits": "+7", "enemy_merits": None}, "2026-12-11"), 7)
        self.assertEqual(bot.ranked_merits({"merits": "+7", "enemy_merits": "+0"}, "2026-12-11"), 0)


class HidePlayers(unittest.TestCase):
    def test_hidden_players_are_left_out_per_server(self):
        import tempfile
        from types import SimpleNamespace as NS
        old = bot.DB
        with tempfile.TemporaryDirectory() as tmp:
            bot.DB = os.path.join(tmp, "e.db")
            try:
                roles = [NS(name="111"), NS(name="222"), NS(name="Member")]
                here, other = NS(id=1, roles=roles), NS(id=2, roles=roles)
                conn = bot._hidden_db()
                conn.execute("INSERT INTO leaderboard_hidden VALUES ('1', '111', 'Someone')")
                conn.commit()
                conn.close()
                self.assertEqual(bot.hidden_lords(here), {"111": "Someone"})
                self.assertEqual([l["account_id"] for l in bot.get_leaderboard_lords(here)], ["222"])
                self.assertEqual(len(bot.get_leaderboard_lords(other)), 2)
                self.assertEqual(len(bot.get_all_lords_from_guild(here)), 2)   # still tracked
            finally:
                bot.DB = old


class ManaSpent(unittest.TestCase):
    def test_uses_each_tiers_own_rate(self):
        t4, t5 = bot.mana_per_t4(), bot.mana_per_t5()
        st = {"t4_healed": "+1,000", "t5_healed": "+2,000", "t45_healed": "+3,000"}
        self.assertEqual(bot.healing_mana_spent(st, "2026-12-11"), (1000 * t4 + 2000 * t5, True))
        self.assertEqual(bot.healing_mana_spent({"t45_healed": "+3,000"}, "2026-12-11"), (3000 * t5, False))
        self.assertEqual(bot.healing_mana_spent({}, "2026-12-11"), (0, False))


class FindAccount(unittest.TestCase):
    """!find against a pretend Call of Stats with 3,000 players."""

    def setUp(self):
        import random
        import find_account as fa
        self.fa, rnd = fa, random.Random(4)
        fa.Finder._pages.clear()
        self.world = {}
        for i in range(1, 3001):
            size = (i / 100) ** -0.4
            self.world[str(10000 + i)] = {"server": rnd.randint(1, 1000), **{
                k: int(base * size * rnd.uniform(.8, 1.2)) for k, base in zip(
                    fa.LABELS, (3.6e8, 2.9e9, 3.1e7, 4100, 4400, 738000, 645000, 1.7e9))}}
        self.requests = 0

    async def site(self, url):
        import urllib.parse as up
        self.requests += 1
        u = up.urlparse(url)
        if u.path.startswith("/lord/"):
            a = self.world[u.path.rsplit("/", 1)[1]]
            return "".join(f'<span class="subtle">{label}</span>\n <div class="value">{a[k]:,}</div>'
                           for k, label in self.fa.LABELS.items())
        q = dict(up.parse_qsl(u.query))
        if q.get("lord_id"):
            a = self.world[q["lord_id"]]
            return ("<title>Global Leaderboard Results</title><tr><td>1</td><td>%s</td><td>P</td><td>#%s</td><td>-</td>"
                    "<td>%s</td></tr>" % (q["lord_id"], a["server"], f"{a[q['main_stat']]:,}"))
        servers = set(map(int, q["server"].split(","))) if q.get("server") else None
        rows = sorted((x for x in self.world.items() if not servers or x[1]["server"] in servers),
                      key=lambda x: -x[1][q["main_stat"]])[:100]
        return "<title>Global Leaderboard Results</title>" + "".join(
            f"<tr><td>{n}</td><td>{i}</td><td>P{i}</td><td>#{a['server']}</td><td>-</td><td>{a[q['main_stat']]:,}</td></tr>"
            for n, (i, a) in enumerate(rows, 1))

    def find(self, numbers, site=None):
        import asyncio
        return asyncio.run(self.fa.Finder(self.fa.read_targets(numbers), site or self.site, pause=0, retry_after=0).run())

    def shot(self, lord):
        s = {k: f"{int(v * .995):,}" for k, v in self.world[lord].items() if k in self.fa.LABELS}
        return {**s, "highest_power": f"{self.world[lord]['highest_power']:,}"}

    def test_one_broken_page_does_not_end_the_search(self):
        """The site answered HTTP 500 for the player's own page after the leaderboards had already found him."""
        async def no_profiles(url):
            if "/lord/" in url:
                raise self.fa.SiteBusy("HTTP 500")
            return await self.site(url)
        r = self.find(self.shot("10900"), no_profiles)
        self.assertEqual((r["hit"]["id"], r["hit"]["level"]), ("10900", "sure"))

        tries = {}

        async def fails_first_time(url):
            tries[url] = tries.get(url, 0) + 1
            if tries[url] == 1 and len(tries) % 5 == 0:
                raise self.fa.SiteBusy("HTTP 500")
            return await self.site(url)
        self.fa.Finder._pages.clear()
        self.assertEqual(self.find(self.shot("10900"), fails_first_time)["hit"]["id"], "10900")

    def test_finds_big_and_mid_size_accounts(self):
        for lord in ("10020", "10900"):
            shot = {k: f"{int(v * .995):,}" for k, v in self.world[lord].items() if k in self.fa.LABELS}
            shot["highest_power"] = f"{self.world[lord]['highest_power']:,}"
            r = self.find(shot)
            self.assertEqual((r["hit"] or {}).get("id"), lord)
            self.assertLessEqual(r["used"], self.fa.MAX_REQUESTS)

    def test_no_match_is_said_plainly(self):
        r = self.find({"highest_power": "999,111,222", "units_killed": "123,456,789", "units_dead": "77,000,001"})
        self.assertIsNone(r["hit"])
        self.assertLessEqual(self.requests, self.fa.MAX_REQUESTS)

    def test_reading_numbers(self):
        T = self.fa.Target
        t = T("56?,509,416")
        self.assertTrue(t.exact(563509416) and not t.exact(563027372) and t.fits(563027372))
        self.assertTrue(T("122.8m").fits(122_840_000) and not T("122.8m").exact(122_800_000))
        self.assertEqual(list(self.fa.read_targets({"victories": "n/a", "defeats": "???", "units_dead": "5,000"})), ["units_dead"])
        self.assertEqual(bot._find_json('Here: ```json\n{"victories": "1,2", "name": null}\n```'), {"victories": "1,2"})
        self.assertEqual(bot._find_json("no numbers"), {})

    def test_site_down_is_not_a_wrong_answer(self):
        async def down(url):
            return "<title>502: Bad gateway</title>"
        import asyncio
        with self.assertRaises(self.fa.SiteBusy):
            asyncio.run(self.fa.Finder(self.fa.read_targets({"victories": "500,000", "defeats": "400,000"}), down, pause=0,
                                       retry_after=0).run())


class NameHistory(unittest.TestCase):
    PAGE = ("<h1 class='x higher-value'></h1>".replace("'", '"').replace("></", ">\n Super 乂 Cow\n</") + """
      <div class="lord-glass history-dropdown"><div class="dropdown-header" id="nameHistoryDropdownHeader"><h3>Lord Name History</h3></div>
      <div class="history-grid"> <div class="history-item">AngryJack杰克</div>
      <div class="history-item">Tom &amp; J</div> <div class="history-item">Super 乂 Cow</div></div></div>
      <div class="lord-glass history-dropdown"><div class="dropdown-header" id="serverHistoryDropdownHeader"></div>
      <div class="history-item">176</div><div class="history-item">357</div></div><script>x</script>""")

    def test_names_and_servers_stay_apart(self):
        import find_account
        self.assertEqual(find_account.parse_history(self.PAGE), {
            "name": "Super 乂 Cow", "names": ["AngryJack杰克", "Tom & J", "Super 乂 Cow"], "servers": ["176", "357"]})
        self.assertIsNone(find_account.parse_history("<title>Login</title>"))

    def test_the_ai_can_ask_for_it(self):
        self.assertIn("get_name_history", [t["name"] for t in bot.ASK_TOOLS])


class Logging(unittest.TestCase):
    def test_bot_messages_reach_the_log(self):
        """The web server used to take over logging, so every log_info() line was dropped."""
        import subprocess
        code = ("import sys, time; sys.path.insert(0, %r); import bot; time.sleep(1); "
                "bot.log_info('hello-info'); bot.log_error('hello-error')") % ROOT
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90, cwd=ROOT,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertIn("hello-info", r.stdout)
        self.assertIn("hello-error", r.stderr)
        self.assertNotIn("hello-error", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=1)
