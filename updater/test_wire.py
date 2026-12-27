"""Stdlib tests for the offseason wire. Headlines are real ones from Dec 2026."""
import json, os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import update, wire

wire.PAUSE = 0

NOW = datetime(2026, 12, 26, 22, 0, tzinfo=timezone.utc)
quiet = lambda *a: None


def item(title, hours=1, source="Yahoo Sports", url="https://x.test/a"):
    return {"title": title, "source": source, "url": url, "at": NOW - timedelta(hours=hours)}


def titles(side, *items):
    return [i["title"] for i in wire.pick(side, items, NOW)]


class TagTest(unittest.TestCase):
    def check(self, side, want, *heads):
        for h in heads:
            with self.subTest(h): self.assertEqual(wire.tag_for(side, h), want)

    def test_uw_portal(self):
        self.check("uw", "portal", "Washington running back Brian Bonner Jr. enters transfer portal",
                   "Huskies' second leading rusher announces he'll enter transfer portal")

    def test_uw_news(self):
        self.check("uw", "news", "Washington QB Demond Williams Jr. agrees to return for 2027",
                   "Sources: Receiver recruit Osani Gayles flips from Alabama to Washington")

    def test_uw_noise(self):
        self.check("uw", None, "Washington State gets transfer portal commitment", "Washington Transfer Portal Tracker 2026",
                   "UW Football: Should Washington Huskies Pursue Reunion With Former Running Back?",
                   "Huskies basketball signs transfer guard", "UConn Huskies QB enters transfer portal",
                   "Washington football announces two promotions on strength staff",
                   "Uncertainty looms at RB for Washington as transfer portal approaches")

    def test_ducks_only_get_bad_news(self):
        self.check("ducks", "portal", "Oregon wide receiver Messiah Hampton entering transfer portal")
        self.check("ducks", None, "Oregon State Losing Former All-State WR to Transfer Portal",
                   "Star QB leaving Michigan transfers to Oregon", "QB Dante Moore returning to Oregon for 2027",
                   "Former Oregon target, Maryland EDGE Zion Elee to enter transfer portal")

    def test_never_joke_next_to_pain(self):
        for side, team in (("uw", "Washington"), ("ducks", "Oregon")):
            self.check(side, None, f"{team} WR enters transfer portal after father's death",
                       f"{team} loses starter to season-ending injury, leaves portal", f"{team} LB arrested, leaves program for portal")


class PickTest(unittest.TestCase):
    def test_one_slot_per_story_best_source_wins(self):
        self.assertEqual(titles("ducks",
            item("Oregon freshman WR Messiah Hampton to enter transfer portal, per report", 1),
            item("Oregon wide receiver Messiah Hampton entering transfer portal", 2, "OregonLive.com"),
            item("Oregon, Dan Lanning Set to Lose Rising Offensive Weapon to Transfer Portal", 2)),
            ["Oregon wide receiver Messiah Hampton entering transfer portal"])

    def test_surname_alone_is_the_same_story(self):
        self.assertEqual(len(titles("uw", item("Washington Specialist Luke Dunne Bids Adieu, Set to Enter Portal", 40),
                                    item("Dunne Is Done with UW, Will Test Portal", 60))), 1)

    def test_two_players_are_two_stories_newest_first(self):
        self.assertEqual(titles("uw", item("Washington Reserve DL Omar Khan to Enter Transfer Portal", 9),
                                item("Washington running back Brian Bonner Jr. enters transfer portal", 2)),
            ["Washington running back Brian Bonner Jr. enters transfer portal", "Washington Reserve DL Omar Khan to Enter Transfer Portal"])

    def test_unknown_outlets_old_news_and_bad_links_are_dropped(self):
        h = "Washington running back Brian Bonner Jr. enters transfer portal"
        self.assertEqual(titles("uw", item(h, source="Demokratis.co.id"), item(h, hours=24 * 40), item(h, url="javascript:alert(1)")), [])


RSS = ("<rss><channel><item><title>Washington WR Joe Smith enters transfer portal - Yahoo Sports</title><link>https://n.test/1</link>"
       "<pubDate>Sat, 26 Dec 2026 20:00:00 GMT</pubDate><source url='https://y.test'>Yahoo Sports</source></item></channel></rss>")


class BuildTest(unittest.TestCase):
    OLD = {"uw": {"checked": "2026-12-20T00:00:00+00:00", "items": [1]}, "ducks": {"checked": "2026-12-20T00:00:00+00:00", "items": [2]}}

    def test_one_dead_side_keeps_its_old_headlines_and_time(self):
        def fetch(url):
            if "Oregon" in url or url.endswith("2483"): raise OSError("403")
            return json.dumps({"articles": [{"type": "Media"}]}) if url.startswith(wire.ESPN_NEWS) else RSS
        out = wire.build(self.OLD, fetch, NOW, quiet)
        self.assertEqual(out["ducks"], self.OLD["ducks"])
        self.assertEqual([i["title"] for i in out["uw"]["items"]], ["Washington WR Joe Smith enters transfer portal"])
        self.assertEqual(out["uw"]["checked"], NOW.isoformat())

    def test_one_blocked_search_keeps_headlines_and_is_not_a_fresh_check(self):
        # First deploy, 2026-12-26: Google 429'd two searches and Bonner vanished from the card.
        bonner = {"title": "Washington running back Brian Bonner Jr. enters transfer portal", "url": "https://n.test/2",
                  "source": "Huskies Wire", "tag": "portal", "at": "2026-12-25T00:31+00:00"}
        old = {**self.OLD, "uw": {"checked": "2026-12-26T18:00:00+00:00", "items": [bonner]}}
        def fetch(url):
            if "when%3A7d" in url or "2483" in url or "Oregon" in url: raise OSError("429")
            return json.dumps({"articles": [{"type": "Media"}]}) if url.startswith(wire.ESPN_NEWS) else RSS
        out = wire.build(old, fetch, NOW, quiet)["uw"]
        self.assertEqual([i["title"] for i in out["items"]], ["Washington WR Joe Smith enters transfer portal", bonner["title"]])
        self.assertEqual(out["checked"], "2026-12-26T18:00:00+00:00")

    def test_empty_feeds_count_as_failure(self):
        fetch = lambda u: "{}" if u.startswith(wire.ESPN_NEWS) else "<rss><channel/></rss>"
        self.assertIsNone(wire.build(self.OLD, fetch, NOW, quiet))

    def test_espn_roundups_are_skipped(self):
        def art(head, *teams):
            return {"type": "Story", "headline": head, "published": "2026-12-26T20:00:00Z", "links": {"web": {"href": "https://e.test"}},
                    "categories": [{"type": "team", "teamId": t} for t in teams]}
        got = wire.parse_espn(json.dumps({"articles": [art("ours", 264), art("roundup", *range(260, 270))]}), "264")
        self.assertEqual([i["title"] for i in got], ["ours"])


class UpdaterTest(unittest.TestCase):
    def test_google_is_not_asked_every_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "wire")
            with open(path, "w") as f: f.write("{}")
            with mock.patch.multiple(update, WIRE=path, log=quiet), \
                 mock.patch.object(update.wire, "build", return_value=None) as build:
                update.refresh_wire({"games": []}); self.assertEqual(build.call_count, 0)
                os.utime(path, (0, 0))
                update.refresh_wire({"games": []}); self.assertEqual(build.call_count, 1)

    def test_season_window(self):
        g = lambda *st: {"games": [{"bye": True}] + [{"status": s} for s in st]}
        self.assertFalse(update.in_season(g("pre", "pre")))
        self.assertTrue(update.in_season(g("post", "pre")))
        self.assertFalse(update.in_season(g("post", "post")))

    def test_wire_crash_does_not_break_the_cycle(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.multiple(update, SCHEDULE=os.path.join(d, "s"), WEATHER=os.path.join(d, "w"), WIRE=os.path.join(d, "wire"),
                                 merge_schedule=lambda: ({"games": []}, False), fetch_oregon=lambda: None, log=quiet), \
             mock.patch.object(update.wire, "build", side_effect=RuntimeError("boom")):
            self.assertEqual(update.run_once(), {"games": []})
            self.assertFalse(os.path.exists(os.path.join(d, "wire")))


if __name__ == "__main__":
    unittest.main()
