"""Stdlib unit tests for the updater. Run: python3 -m unittest updater/test_update.py"""
import json, os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import update
from update import current_rank, fetch_live_summary, Notifier


def ev(date, status, rank):
    return {"date": date, "kickoff": None, "status": status, "rank": rank}


class CurrentRankTest(unittest.TestCase):
    def test_uses_next_unplayed_game(self):
        events = [ev("2026-09-06", "post", 19), ev("2026-09-12", "pre", 17)]
        self.assertEqual(current_rank(events), 17)

    def test_unranked_next_game_means_unranked(self):
        # Dropping out of the poll must not fall back to an older ranked game.
        events = [ev("2026-09-06", "post", 19), ev("2026-09-12", "pre", None)]
        self.assertIsNone(current_rank(events))

    def test_season_over_uses_last_game(self):
        events = [ev("2026-09-06", "post", None), ev("2026-11-28", "post", 12)]
        self.assertEqual(current_rank(events), 12)

    def test_no_events(self):
        self.assertIsNone(current_rank([]))


class LiveSummaryTest(unittest.TestCase):
    PAYLOAD = {"header": {"competitions": [{
        "status": {"period": 2, "displayClock": "1:23", "type": {"shortDetail": "1:23 - 2nd"}},
        "competitors": [{"id": "264", "homeAway": "home", "score": "10"},
                        {"id": "328", "homeAway": "away", "score": "7"}]}]}}

    def test_scores_from_summary_strings(self):
        live = fetch_live_summary("401858446", 264, fetch=lambda url: self.PAYLOAD)
        self.assertEqual((live["us"], live["them"]), (10, 7))
        self.assertEqual(live["status"]["displayClock"], "1:23")

    def test_missing_scores_returns_none(self):
        payload = {"header": {"competitions": [{"competitors": [{"id": "264", "score": None}, {"id": "328", "score": None}]}]}}
        self.assertIsNone(fetch_live_summary("x", 264, fetch=lambda url: payload))

    def test_fetch_error_returns_none(self):
        def boom(url): raise OSError("403")
        self.assertIsNone(fetch_live_summary("x", 264, fetch=boom))


def espn_event(eid, date, us, them, done=True, **comp):
    """us/them = (team id, location, score)."""
    def side(t, ha):
        return {"homeAway": ha, "team": {"id": t[0], "location": t[1], "abbreviation": t[1][:3].upper()},
                "score": {"value": t[2]} if t[2] is not None else None}
    return {"id": eid, "date": date, "competitions": [{
        "timeValid": True, "competitors": [side(us, "home"), side(them, "away")],
        "status": {"type": {"completed": done, "state": "post" if done else "pre"}}, **comp}]}


class OregonTest(unittest.TestCase):
    REG = {"events": [espn_event("1", "2026-11-29T00:30Z", ("2483", "Oregon", 27), ("264", "Washington", 33))]}
    POST = {"events": [espn_event("2", "2026-12-30T02:00Z", ("2483", "Oregon", None), ("248", "Houston", None), done=False)]}

    def test_bowl_season_keeps_regular_season_losses(self):
        with mock.patch.object(update, "fetch_json", lambda u: self.POST if "seasontype=3" in u else self.REG):
            o = update.fetch_oregon()
        self.assertEqual(o["record"], {"w": 0, "l": 1})
        self.assertEqual(o["last_loss"]["opponent"], "Washington")
        self.assertEqual(o["next"]["opponent"], "Houston")

    def test_half_a_season_keeps_last_good(self):
        def fetch(u):
            if "seasontype=3" in u: raise TimeoutError("slow")
            return self.REG
        with mock.patch.object(update, "fetch_json", fetch):
            self.assertIsNone(update.fetch_oregon())


class OregonRolloverTest(unittest.TestCase):
    def test_last_loss_stays_until_they_play_again(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "oregon.json")
            fresh, played = {"record": {"w": 0, "l": 0}}, {"record": {"w": 1, "l": 0}}
            self.assertEqual(update.oregon_to_show(fresh, p), fresh)
            old = {"record": {"w": 8, "l": 4}}
            with open(p, "w") as f: json.dump(old, f)
            self.assertEqual(update.oregon_to_show(fresh, p), old)
            self.assertEqual(update.oregon_to_show(played, p), played)


class SeedTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.dir = d.name
        self.seed, self.live = os.path.join(d.name, "seed.json"), os.path.join(d.name, "schedule.json")

    def put(self, path, **kw):
        with open(path, "w") as f: json.dump(kw, f)

    def get(self, path):
        with open(path) as f: return json.load(f)

    def test_missing_live_file_is_seeded(self):
        self.put(self.seed, season=2026)
        self.assertTrue(update.ensure_schedule(self.seed, self.live))
        self.assertEqual(self.get(self.live), {"season": 2026})

    def test_live_results_survive_a_restart(self):
        self.put(self.seed, season=2026); self.put(self.live, season=2026, record="9-4")
        update.ensure_schedule(self.seed, self.live)
        self.assertEqual(self.get(self.live)["record"], "9-4")

    def test_new_season_archives_the_old_one(self):
        self.put(self.seed, season=2027); self.put(self.live, season=2026, record="9-4")
        update.ensure_schedule(self.seed, self.live)
        self.assertEqual(self.get(self.live), {"season": 2027})
        self.assertEqual(self.get(os.path.join(self.dir, "schedule-2026.json"))["record"], "9-4")

    def test_no_seed_no_live(self):
        self.assertFalse(update.ensure_schedule(self.seed, self.live))

    def test_bowl_rematch_does_not_overwrite_regular_season(self):
        self.put(self.live, season=2026, games=[{"id": "asu", "opponent": "Arizona State", "abbr": "ARI", "date": "2026-09-06"}])
        us = lambda n: ("264", "Washington", n)
        reg = {"events": [espn_event("1", "2026-09-06T20:00Z", us(10), ("9", "Arizona State", 7))]}
        post = {"events": [espn_event("2", "2026-12-23T01:30Z", us(41), ("9", "Arizona State", 23))]}
        with mock.patch.object(update, "fetch_json", lambda u: post if "seasontype=3" in u else reg), \
             mock.patch.object(update, "SCHEDULE", self.live):
            for _ in range(2):  # second pass: the appended bowl must match itself
                sched, _changed = update.merge_schedule(); self.put(self.live, **sched)
        self.assertEqual([g["result"] for g in sched["games"]], ["W 10-7", "W 41-23"])


class SeasonGuardTest(unittest.TestCase):
    """ESPN's default season and ours roll over on different days."""
    US = ("264", "Washington")

    def merge(self, sched, reg, post=()):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        live = os.path.join(d.name, "schedule.json")
        with open(live, "w") as f: json.dump(sched, f)
        with mock.patch.object(update, "fetch_json",
                               lambda u: {"events": list(post if "seasontype=3" in u else reg)}), \
             mock.patch.object(update, "SCHEDULE", live):
            return update.merge_schedule()[0]

    def event(self, year, *a, **kw):
        return {**espn_event(*a, **kw), "season": {"year": year}}

    def test_new_seed_ignores_last_seasons_scores(self):
        wsu = {"id": "wsu", "opponent": "Washington State", "abbr": "WSU", "date": "2027-08-28", "result": None}
        out = self.merge({"season": 2027, "games": [dict(wsu)]},
            [self.event(2026, "1", "2026-09-06T20:00Z", (*self.US, 24), ("265", "Washington State", 10))],
            [self.event(2026, "2", "2026-12-23T01:40Z", (*self.US, 41), ("9", "Arizona State", 23))])
        self.assertEqual(out["games"], [wsu])
        self.assertEqual(out["record"], {"w": 0, "l": 0})

    def test_finished_season_survives_espn_rolling_over(self):
        wsu = {"id": "wsu", "opponent": "Washington State", "abbr": "WSU", "date": "2026-09-06", "result": "W 24-10"}
        out = self.merge({"season": 2026, "rank": 22, "games": [dict(wsu)]},
            [self.event(2027, "3", "2027-08-28T20:00Z", (*self.US, None), ("265", "Washington State", None), done=False),
             self.event(2027, "4", "2027-09-11T20:00Z", (*self.US, None), ("2502", "Portland State", None), done=False)])
        self.assertEqual(out["games"], [wsu])
        self.assertEqual(out["rank"], 22)

    def test_big_ten_dates_slot_into_an_undated_slate(self):
        g = lambda i, opp, date=None: {"id": i, "opponent": opp, "date": date, "kickoff": date and date + "T12:30:00-07:00", "status": "pre"}
        out = self.merge({"season": 2027, "games": [g("wsu", "Washington State", "2027-08-28"), g("prst", "Portland State", "2027-09-11"),
                                                   g("ore", "Oregon"), g("usc", "USC")]},
            [self.event(2027, "7", "2027-09-04T19:30Z", (*self.US, None), ("30", "USC", None), done=False),
             self.event(2027, "8", "2027-10-02T19:30Z", (*self.US, None), ("99", "Purdue", None), done=False)])
        self.assertEqual([(x["id"], x["date"]) for x in out["games"]],
            [("wsu", "2027-08-28"), ("usc", "2027-09-04"), ("prst", "2027-09-11"), ("added-purdue", "2027-10-02"), ("ore", None)])
        self.assertFalse(out["games"][3]["postseason"])  # a late slate change is not a bowl
        self.assertFalse(update.game_is_hot(out)); self.assertEqual(update.fetch_weather(out)["games"], {})

    def test_real_seed_survives_a_season_espn_has_not_published(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "seed", "schedule.json")) as f: seed = json.load(f)
        out = self.merge(seed, [])
        self.assertEqual(out["games"], seed["games"])
        self.assertEqual(len(out["games"]), 12)
        self.assertEqual(sum(x["home"] for x in out["games"]), 7)

    def test_january_game_belongs_to_the_season_before(self):
        out = self.merge({"season": 2026, "games": []}, [],
            [self.event(2026, "5", "2027-01-02T01:00Z", (*self.US, 30), ("9", "Arizona State", 20))])
        self.assertEqual([g["result"] for g in out["games"]], ["W 30-20"])
        # ... even if ESPN ever drops the season block
        self.assertEqual(update.event_season({"date": "2027-01-02T01:00Z"}), 2026)
        self.assertEqual(update.event_season({"date": "2027-08-28T20:00Z"}), 2027)


class BowlTest(unittest.TestCase):
    def test_parse_event_reads_bowl_and_venue(self):
        e = update.parse_event(espn_event("9", "2026-12-23T01:30Z", ("264", "Washington", None), ("9", "Arizona State", None),
            done=False, neutralSite=True, notes=[{"headline": "Independence Bowl"}],
            venue={"address": {"city": "Shreveport", "state": "LA", "zipCode": "71109"}}))
        self.assertEqual((e["bowl"], e["city"], e["zip"]), ("Independence Bowl", "Shreveport, LA", "71109"))

    def test_neutral_site_is_never_seattle(self):
        geo = {"results": [{"country_code": "MX", "latitude": 1, "longitude": 2},
                           {"country_code": "US", "latitude": 32.5, "longitude": -93.8}]}
        with mock.patch.object(update, "fetch_json", lambda u: geo):
            self.assertEqual(update.locate({"home": True, "neutral": True, "zip": "71109"}), (32.5, -93.8))
        self.assertIsNone(update.locate({"home": True, "neutral": True}))
        self.assertEqual(update.locate({"home": True}), (update.HOME_LAT, update.HOME_LON))


class NotifierTest(unittest.TestCase):
    T0 = datetime(2026, 9, 12, 12, 0, tzinfo=timezone.utc)

    def make(self):
        sent = []
        self.now = self.T0
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".json"); tmp.close(); os.unlink(tmp.name)
        n = Notifier(url="http://ntfy/test", hours=6, state_path=tmp.name,
                     post=lambda url, title, body, **kw: sent.append(title), clock=lambda: self.now)
        return n, sent, tmp.name

    def sched(self, hours_ago, err=None):
        d = {"updated": (self.now - timedelta(hours=hours_ago)).isoformat()}
        if err: d["sync_error"] = err
        return d

    def test_fresh_data_is_quiet(self):
        n, sent, _ = self.make()
        n.check(self.sched(1)); self.assertEqual(sent, [])

    def test_alerts_once_then_recovers_once(self):
        n, sent, path = self.make()
        n.check(self.sched(7, "403")); n.check(self.sched(8, "403"))
        self.assertEqual(len(sent), 1); self.assertIn("stale", sent[0])
        # state survives a restart
        n2 = Notifier(url="http://ntfy/test", hours=6, state_path=path,
                      post=lambda url, title, body, **kw: sent.append(title), clock=lambda: self.now)
        n2.check(self.sched(9, "403")); self.assertEqual(len(sent), 1)
        n2.check(self.sched(0)); n2.check(self.sched(0))
        self.assertEqual(len(sent), 2); self.assertIn("recovered", sent[1])

    def test_send_failure_retries_next_cycle(self):
        n, sent, _ = self.make()
        def boom(url, title, body, **kw): raise OSError("down")
        n.post = boom; n.check(self.sched(7)); self.assertFalse(n.state["alerted"])
        n.post = lambda url, title, body, **kw: sent.append(title)
        n.check(self.sched(7)); self.assertEqual(len(sent), 1)

    def test_titles_are_header_safe(self):
        # HTTP headers are latin-1; an emoji title made the first live test fail.
        n, sent, _ = self.make()
        n.check(self.sched(7)); n.check(self.sched(0)); n.test()
        for t in sent: t.encode("latin-1")

    def test_disabled_without_url(self):
        n, sent, _ = self.make(); n.url = ""
        n.check(self.sched(48)); self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
