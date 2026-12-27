"""The Offseason Wire: Husky portal and big-news headlines, plus Oregon's bad ones.

Reads Google News searches and ESPN's team news (no keys), throws most of it away, and
writes a few headlines with links. Never touches the schedule. The card is snarky, so
anything about injuries, deaths, families or the police is dropped before it gets there.
Dry run against the real feeds: `python3 wire.py`
"""
import json, re, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

GOOGLE = "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
ESPN_NEWS = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/news?limit=50&team="
FEEDS = {
    "uw": [GOOGLE + urllib.parse.quote('Washington Huskies football "transfer portal" when:30d'),
           GOOGLE + urllib.parse.quote("Washington Huskies football when:7d"),
           ESPN_NEWS + "264"],
    "ducks": [GOOGLE + urllib.parse.quote('Oregon Ducks football "transfer portal" when:30d'),
              GOOGLE + urllib.parse.quote("Oregon Ducks football (loses OR leaving OR decommits OR flips) when:14d"),
              ESPN_NEWS + "2483"],
}
KEEP = {"uw": 5, "ducks": 3}
MAX_AGE = timedelta(days=30)
PAUSE = 5  # seconds between feeds: Google 429s a burst of searches (first deploy, 2026-12-26)

# Google News will index anyone, so only outlets we'd actually click. Most trusted first:
# when several cover one story, the earliest name in this list wins.
SOURCES = ["ESPN", "The Seattle Times", "OregonLive.com", "The Athletic", "AP News", "CBS Sports", "NBC Sports",
           "FOX Sports", "USA Today", "GoHuskies", "University of Washington Athletics", "UW Dawg Pound",
           "247Sports", "On3", "Seattle Sports", "The Olympian", "Tacoma News Tribune", "KING5.com", "KOMO",
           "The Register-Guard", "Huskies Wire", "Ducks Wire", "Sports Illustrated", "Yahoo Sports",
           "Autzen Zoo", "roundtable.io", "SuperWest Sports"]


def rx(*words):
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)


SENSITIVE = rx(r"injur\w*", r"death\w*", "dies", "died", "dead", "dying", r"kill\w*", r"arrest\w*", "charged", "charges",
    r"lawsuit\w*", "sued", "sues", r"assault\w*", r"crash\w*", r"hospital\w*", r"surger\w*", "cancer", r"illness\w*",
    r"medical\w*", r"father\w*", r"dad\w*", r"mother\w*", r"mom\w*", "brother", "sister", "son", "family", r"mourn\w*",
    r"shooting\w*", "shot", "suicide", "mental", "funeral", r"trag\w*", "emotional", "torn", "acl", r"abuse\w*", "police",
    "rape", "sexual", "dui", "overdose", "concussion", "heartbreaking", "allegations?", "accused")
OTHER_SPORT = rx("basketball", "volleyball", "softball", "baseball", "soccer", "rowing", "golf", "tennis",
    "gymnastics", "hoops", "wbb", "mbb", "wnba", "nba", "track")
FILLER = rx("should", "could", "might", "would", "tracker", "ranking", "ranked", "ranks", r"predict\w*", "projected",
    "projection", r"target\w*", "eye", "eyes", "eyeing", "pursue", "fits?", "landing spots?", "destinations?", "grades?",
    "mock", "odds", "betting", "wishes", "await", "awaits", "candidates?", "needs", "finalists?", "stats", "preview",
    "review", "looms", "approaches", "message", "reality check", "rumou?rs?", "story ?lines?", "bigger story",
    "impacts?", "updates?", "opinions?", "takeaways", "history", "strength staff", "(?:former|ex)[ -](?:uw|husky|huskies|washington)")
FILLER_START = re.compile(r"^(?:why|how|what|who|who's|where|when|is|are|can|will|former|ex-|looking back|"
                          r"\d{1,2} |two|three|four|five|six|seven|eight|nine|ten|top)", re.I)
PORTAL = rx("portal", "transfers?", "transferring")
ARRIVES = rx("joins?", "adds?", "picks", "chooses", "to washington", "to uw", "bound", "test", "gains?")
BIG = rx("returns?", "returning", r"agree\w*", "commits?", "committed", "decommits?", "signs?", "signed", "signing day",
    "flips?", "flipped", "hires?", "hired", "fires", "fired", r"promot\w*", "lands?", "resigns?", "extension", "declares?",
    "nfl draft", "drafted", "schedule", "spring game", "leaves", "leaving", "coordinator", "suspended", "named")
UW = rx("washington", "huskies", "husky", "uw", "dawgs")
NOT_UW = rx("washington state", "wsu", "cougs?", "cougars", "commanders", "uconn", "northern illinois",
    "(?:eastern|central|western|george) washington", r"washington,? d\.?c", "oregon", "ducks")
DUCK = rx("oregon", "ducks")
NOT_DUCK = rx("oregon state", "osu", "beavers", "anaheim", "former oregon", "ex-oregon")
DUCK_EXIT = rx("enter", "enters", "entering", "loses?", "losing", "leaves?", "leaving", "exits?", "departs?", "departing")
DUCK_BAD = rx("decommits?", r"flips? from oregon", r"snub\w*", "fired", "violations?", "sanctions?", "collapse", "upset")
DUCK_GOOD = rx("lands?", "signs?", "commits? to oregon", "to oregon", "joins?", "adds?", "wins?", "beats?", "perfect")

# Words that don't identify a story. Two capitalized words outside this list are
# treated as a name, and two headlines sharing a name are the same story.
GENERIC = set("""washington huskies husky uw dawgs oregon ducks football college big ten bowl transfer transfers portal ncaa
nfl cfp season seasons the a an to of in for and on with after before from by at his her their is as per report reports
sources announces announced plans intends set enter enters entering lose loses losing leave leaves leaving exit exits return
returns returning agrees commits commit signs flips star freshman sophomore junior senior starter starters running wide
defensive offensive back backs receiver quarterback tackle guard end edge line lineman linebacker cornerback safety tight
kicker punter wr rb qb ol dl cb te lb coach coaches head coordinator jedd fisch dan lanning alamo independence rose jr sr
player players group bench program new year first second third more another first-year key latest reportedly bound""".split())


def tokens(title):
    return re.findall(r"[A-Za-z][A-Za-z'’\-]*", title)


def story_keys(title):
    """(names in the headline, its distinctive words)"""
    toks = tokens(title)
    ok = lambda t: t[0].isupper() and t.lower() not in GENERIC and len(t) > 1
    names = {(a.lower(), b.lower()) for a, b in zip(toks, toks[1:]) if ok(a) and ok(b)}
    return names, {t.lower() for t in toks} - {"the", "a", "an", "to", "of", "in", "for", "and", "on", "with"}


TOPICS = ("offensive coordinator", "defensive coordinator", "schedule")  # one story at a time


def same_story(a, b):
    """a and b are items. Beyond similar wording: a shared name, a surname on its own
    ("Dunne Is Done"), or an unnamed portal headline ("second leading rusher") landing
    within 12h of a named one."""
    (na, wa), (nb, wb) = story_keys(a["title"]), story_keys(b["title"])
    if na & nb or {n[1] for n in na} & wb or {n[1] for n in nb} & wa:
        return True
    if a["tag"] == b["tag"] == "portal" and bool(na) != bool(nb) and abs(a["at"] - b["at"]) < timedelta(hours=12):
        return True
    if a["tag"] == b["tag"] == "news" and any(t in a["title"].lower() and t in b["title"].lower() for t in TOPICS):
        return True
    return len(wa & wb) / max(1, len(wa | wb)) >= 0.5


def tag_for(side, title):
    """'portal', 'news', or None when the headline isn't worth a slot."""
    if SENSITIVE.search(title) or OTHER_SPORT.search(title) or FILLER.search(title) \
            or FILLER_START.search(title) or title.endswith("?"):
        return None
    if side == "uw":
        if not UW.search(title) or NOT_UW.search(title):
            return None
        moved = BIG.search(title)
        if PORTAL.search(title):
            return "portal" if moved or DUCK_EXIT.search(title) or ARRIVES.search(title) else None
        return "news" if moved else None
    if not DUCK.search(title) or NOT_DUCK.search(title) or DUCK_GOOD.search(title):
        return None
    if PORTAL.search(title) and DUCK_EXIT.search(title):
        return "portal"
    return "news" if DUCK_BAD.search(title) else None


def parse_google(body):
    out = []
    for it in ET.fromstring(body).iter("item"):
        source = (it.findtext("source") or "").strip()
        title = (it.findtext("title") or "").strip().removesuffix(" - " + source)
        out.append({"title": title, "url": it.findtext("link") or "", "source": source,
                    "at": parsedate_to_datetime(it.findtext("pubDate"))})
    return out


def parse_espn(body, team):
    """Only real stories about this team; ESPN tags its roundups with dozens of teams."""
    out = []
    for a in json.loads(body).get("articles") or []:
        teams = {str(c.get("teamId")) for c in a.get("categories") or [] if c.get("type") == "team"}
        if a.get("type") not in ("HeadlineNews", "Story") or team not in teams or len(teams) > 3:
            continue
        out.append({"title": a.get("headline") or "", "source": "ESPN",
                    "url": ((a.get("links") or {}).get("web") or {}).get("href") or "",
                    "at": datetime.fromisoformat(a["published"].replace("Z", "+00:00"))})
    return out


def fetch_text(url):
    # No custom User-Agent, same as update.py: ESPN 403s them.
    with urllib.request.urlopen(url, timeout=15) as r:
        return r.read(5_000_000).decode("utf-8", "replace")


def read_feed(url, fetch):
    body = fetch(url)
    if url.startswith(ESPN_NEWS):
        if not json.loads(body).get("articles"):
            raise ValueError("no articles")
        return parse_espn(body, url.rsplit("=", 1)[1])
    items = parse_google(body)
    if not items:  # these searches are never truly empty, so this means a block or a format change
        raise ValueError("no items")
    return items


def pick(side, items, now):
    """Filter, collapse duplicate coverage, newest first."""
    rank = {s: i for i, s in enumerate(SOURCES)}
    good = []
    for it in items:
        tag = tag_for(side, it["title"])
        if tag and it["source"] in rank and it["url"].startswith(("https://", "http://")) \
                and timedelta(0) <= now - it["at"] + timedelta(hours=1) <= MAX_AGE:
            good.append({**it, "tag": tag})
    # Headlines that name someone go first, so the vague version is the one dropped.
    good.sort(key=lambda i: (not story_keys(i["title"])[0], rank[i["source"]], i["at"]))
    kept = []
    for it in good:
        if not any(same_story(it, k) for k in kept):
            kept.append(it)
    kept.sort(key=lambda i: i["at"], reverse=True)
    return [{**i, "at": i["at"].astimezone(timezone.utc).isoformat(timespec="minutes")} for i in kept[:KEEP[side]]]


def build(previous=None, fetch=fetch_text, now=None, log=print):
    """New wire dict, or None if nothing could be read. When any of a side's
    feeds fail, its old headlines stay in the running and `checked` keeps its old time, so
    the page never claims a fresh check it didn't get."""
    now = now or datetime.now(timezone.utc)
    jobs = [(side, url) for side, urls in FEEDS.items() for url in urls]

    def attempt(job):
        try:
            return read_feed(job[1], fetch)
        except Exception as e:  # noqa: BLE001 — headlines are garnish
            log(f"wire: a {job[0]} feed failed ({job[1].split('?')[0]}): {e}")
            return None

    results = []
    for n, job in enumerate(jobs):
        if n:
            time.sleep(PAUSE)
        results.append(attempt(job))
    out, any_ok = {}, False
    for side in FEEDS:
        old = (previous or {}).get(side) or {"checked": None, "items": []}
        got = [r for (s, _), r in zip(jobs, results) if s == side and r is not None]
        if not got:
            out[side] = old
            continue
        any_ok = True
        items = [i for r in got for i in r]
        complete = len(got) == len(FEEDS[side])
        if not complete:
            items += [{**i, "at": datetime.fromisoformat(i["at"])} for i in old["items"]]
        out[side] = {"checked": now.isoformat() if complete else old["checked"], "items": pick(side, items, now)}
    return out if any_ok else None


if __name__ == "__main__":
    for side, d in (build() or {}).items():
        print("==", side)
        for i in d["items"]:
            print(f"  {i['at']} [{i['tag']}] {i['title']} ({i['source']})")
