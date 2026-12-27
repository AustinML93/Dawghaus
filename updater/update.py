#!/usr/bin/env python3
"""DawgHaus updater — keeps data/schedule.json fresh from ESPN's free API and
pulls gameday weather from Open-Meteo. Stdlib only, no pip install.

Runs in a loop (interval via UPDATE_INTERVAL secs, default 30 min; drops to
LIVE_INTERVAL while a game is on). It MERGES live data onto the hand-seeded
schedule so the app works even before ESPN populates kickoff times / TV /
scores. Failures are non-fatal: we keep the last good file.

⚠️ ESPN gotcha (bit us Aug–Sep 2026): their Akamai edge returns 403 to custom
User-Agents ("DawgHaus/1.0", and even a spoofed Chrome UA) but happily serves the
stock Python-urllib / curl UAs. So: send NO custom User-Agent. The endpoint
defaults to the current season, so no `?season=` needed either (but see fetch_events).
"""
import json, os, shutil, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone, date, timedelta
from zoneinfo import ZoneInfo

import wire

DATA_DIR = os.environ.get("DATA_DIR", "/data")
SCHEDULE = os.path.join(DATA_DIR, "schedule.json")
SEED = os.environ.get("SEED_SCHEDULE", "/seed/schedule.json")  # hand-written, in git, read-only
WEATHER = os.path.join(DATA_DIR, "weather.json")
OREGON = os.path.join(DATA_DIR, "oregon.json")
WIRE = os.path.join(DATA_DIR, "wire.json")  # offseason headlines, see wire.py
WIRE_INTERVAL = 7200  # Google rate-limits; headlines can wait
TEAM_ID = 264  # Washington Huskies
OREGON_TEAM_ID = 2483  # Oregon Ducks — tracked for shade purposes
INTERVAL = int(os.environ.get("UPDATE_INTERVAL", "1800"))
LIVE_INTERVAL = int(os.environ.get("LIVE_INTERVAL", "120"))  # while a game is on
ESPN = ("https://site.api.espn.com/apis/site/v2/sports/football/"
        f"college-football/teams/{TEAM_ID}/schedule")
ESPN_OREGON = ("https://site.api.espn.com/apis/site/v2/sports/football/"
               f"college-football/teams/{OREGON_TEAM_ID}/schedule")
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search?count=10&name="
PT = ZoneInfo("America/Los_Angeles")
ET = ZoneInfo("America/New_York")  # ESPN encodes "time TBD" as midnight Eastern
# Home games are in Seattle (Husky Stadium). Weather covers those plus neutral-site
# games (bowls), which are located by the venue's zip code.
HOME_LAT, HOME_LON = 47.6503, -122.3018

WX = {0:"clear",1:"mostly clear",2:"partly cloudy",3:"overcast",45:"foggy",48:"foggy",
      51:"drizzle",53:"drizzle",55:"drizzle",61:"light rain",63:"rain",65:"heavy rain",
      71:"light snow",73:"snow",75:"heavy snow",80:"showers",81:"showers",82:"downpour",
      95:"thunderstorms",96:"thunderstorms",99:"thunderstorms"}


def log(*a): print("[dawghaus]", *a, flush=True)


def fetch_json(url):
    # Deliberately no custom User-Agent — ESPN 403s anything that isn't a stock client UA.
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def norm(s):
    return "".join(c for c in (s or "").lower() if c.isalnum())


def slugify(s):
    return "-".join((s or "").lower().split())


def compute_record(games):
    """W-L derived from completed games' 'result' strings ('W 34-10' / 'L 10-34')."""
    w = l = 0
    for g in games:
        r = g.get("result")
        if not r:
            continue
        if r.startswith("W"):
            w += 1
        elif r.startswith("L"):
            l += 1
    return {"w": w, "l": l}


def score_val(c):
    s = c.get("score")
    if isinstance(s, dict):
        s = s.get("value", s.get("displayValue"))
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def parse_espn_date(s):
    """ESPN dates look like 2026-09-06T20:00Z."""
    return datetime.strptime(s, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)


def event_season(ev):
    """Season year of a raw ESPN event. January games belong to the year before."""
    year = (ev.get("season") or {}).get("year")
    if year:
        return int(year)
    d = parse_espn_date(ev["date"])
    return d.year - 1 if d.month < 7 else d.year


def get_rank(competitor):
    """AP/curated rank off a competitor entry. ESPN uses 99 for 'unranked'."""
    if not competitor:
        return None
    r = (competitor.get("curatedRank") or {}).get("current")
    if r is None or r >= 99:
        return None
    return r


def current_rank(events):
    """ESPN stamps each event with the rank AT THAT TIME, so the opener would
    freeze the preseason rank all year. The next unplayed game carries the
    current poll, and "unranked" there is a real answer (we dropped out) — do
    NOT fall back to an older ranked game in that case. Only when the season
    is over (no upcoming game) use the most recent game's rank."""
    ordered = sorted(events, key=lambda e: (e["date"], e["kickoff"] or ""))
    upcoming = [e for e in ordered if e.get("status") != "post"]
    if upcoming:
        return upcoming[0].get("rank")
    for e in ordered[::-1]:
        if e.get("rank") is not None:
            return e["rank"]
    return None


ESPN_SUMMARY = ("https://site.api.espn.com/apis/site/v2/sports/football/"
                "college-football/summary?event={id}")


def fetch_live_summary(event_id, team_id, fetch=None):
    """Scores for an in-progress game from the summary endpoint (the schedule
    endpoint has none until final). Returns {us, them, status} or None."""
    if not event_id:
        return None
    try:
        data = (fetch or fetch_json)(ESPN_SUMMARY.format(id=event_id))
        comp = (((data.get("header") or {}).get("competitions")) or [{}])[0]
        comps = comp.get("competitors") or []
        us = next((c for c in comps if str(c.get("id")) == str(team_id)), None)
        them = next((c for c in comps if c is not us), None)
        u, t = score_val(us or {}), score_val(them or {})
        if u is None or t is None:
            return None
        return {"us": u, "them": t, "status": comp.get("status") or {}}
    except Exception as e:  # never let a live-score miss break the merge
        log(f"  summary fetch failed for event {event_id}: {e}")
        return None


def parse_event(ev, team_id=TEAM_ID):
    """Pull the bits we care about from one ESPN event, from team_id's POV."""
    comp = (ev.get("competitions") or [{}])[0]
    comps = comp.get("competitors") or []
    us = next((c for c in comps if str(c.get("team", {}).get("id")) == str(team_id)), None)
    them = next((c for c in comps if c is not us), None)
    if not them or not ev.get("date"):
        return None
    utc = parse_espn_date(ev["date"])
    time_valid = bool(comp.get("timeValid", False))
    if time_valid:
        local = utc.astimezone(PT)
        kickoff = local.isoformat(timespec="minutes")
        day = local.date().isoformat()
    else:
        # Midnight Eastern placeholder: trust the DATE (in ET), not the time.
        day = utc.astimezone(ET).date().isoformat()
        kickoff = None
    tt = them.get("team", {})
    addr = (comp.get("venue") or {}).get("address") or {}
    out = {
        # ESPN displayName includes the mascot ("Washington State Cougars"); the seed
        # uses the school ("Washington State"). Keep all handles for matching.
        "opponent_name": tt.get("displayName"),
        "opponent_keys": {norm(tt.get("location")), norm(tt.get("abbreviation")),
                          norm(tt.get("displayName")), norm(tt.get("shortDisplayName"))} - {""},
        "opponent": tt.get("location"),
        "abbr": tt.get("abbreviation"),
        "home": (us.get("homeAway") == "home") if us else None,
        "neutral": bool(comp.get("neutralSite", False)),
        "bowl": next((n["headline"] for n in (comp.get("notes") or []) if n.get("headline")), None),
        "city": ", ".join(x for x in (addr.get("city"), addr.get("state")) if x) or None,
        "zip": addr.get("zipCode"),
        "rank": get_rank(us),
        "espnId": ev.get("id"),
        "season": event_season(ev),
        "date": day,
        "kickoff": kickoff,
        "timeConfirmed": time_valid,
        "tv": None,
        "result": None,
        "status": "pre",
        "live": None,
    }
    # TV / broadcast
    for b in (comp.get("broadcasts") or []):
        name = (b.get("media") or {}).get("shortName") or (b.get("names") or [None])[0]
        if name:
            out["tv"] = name
            break
    if not out["tv"]:
        for b in (comp.get("geoBroadcasts") or []):
            name = (b.get("media") or {}).get("shortName")
            if name:
                out["tv"] = name
                break
    # Status: pre / in / post, plus live score while in progress
    st = (comp.get("status") or {})
    stype = st.get("type") or {}
    state = stype.get("state") or "pre"
    out["status"] = "post" if stype.get("completed") else state
    u, t = (score_val(us) if us else None), score_val(them)
    if out["status"] == "in" and (u is None or t is None):
        # ⚠️ The team schedule endpoint returns score: null while a game is IN
        # PROGRESS (seen 2026-09-12 vs Utah State, 85 minutes in). The event
        # summary endpoint has the live score, so pull it from there.
        live = fetch_live_summary(ev.get("id"), team_id)
        if live:
            u, t = live["us"], live["them"]
            st = live["status"] or st
            stype = st.get("type") or stype
    if out["status"] == "in" and u is not None and t is not None:
        out["live"] = {
            "us": u, "them": t,
            "period": st.get("period"),
            "clock": st.get("displayClock"),
            "detail": stype.get("shortDetail"),
        }
    if out["status"] == "post" and u is not None and t is not None:
        out["result"] = f"{'W' if u > t else 'L'} {u}-{t}"
    return out


def fetch_events(url, team_id, season=None):
    """All of a team's games in a season (ESPN's current one by default), parsed. The bare endpoint serves only the
    CURRENT season type: once bowls are set it drops the regular season (Dec 2026:
    Oregon turned "0-0, undefeated"). So ask for both halves, and let either
    failing fail the sync, rather than pass off half a season as fresh."""
    out = []
    for season_type, post in ((2, False), (3, True)):
        for raw in fetch_json(f"{url}?seasontype={season_type}" + (f"&season={season}" if season else "")).get("events") or []:
            ev = parse_event(raw, team_id)
            if ev:
                ev["postseason"] = post
                out.append(ev)
    return out


def ensure_schedule(seed=SEED, live=SCHEDULE):
    """Live data is not in git; start it from the seed. When the seed moves to a new
    season, keep the finished one as schedule-<season>.json and start over."""
    if os.path.exists(seed):
        season = json.load(open(seed)).get("season")
        if os.path.exists(live):
            old = json.load(open(live)).get("season")
            if not (old and season and season > old):
                return True
            archive = os.path.join(os.path.dirname(live), f"schedule-{old}.json")
            shutil.copyfile(live, archive)
            log(f"new season: archived {old} to {archive}")
        shutil.copyfile(seed, live + ".tmp")
        os.replace(live + ".tmp", live)
        log(f"schedule seeded for {season}")
    return os.path.exists(live)


def merge_schedule():
    sched = json.load(open(SCHEDULE))
    try:
        events = fetch_events(ESPN, TEAM_ID, sched.get("season"))
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        log("ESPN fetch failed (keeping last good data):", e)
        sched["sync_error"] = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}: {e}"
        return sched, False

    log(f"ESPN returned {len(events)} events")
    # ESPN's default season and ours roll over on different days. Opponents repeat every
    # year, so without this a new seed fills up with last year's scores, and a finished
    # season gets next year's games written over it.
    season = sched.get("season")
    if season:
        other = sum(e["season"] != season for e in events)
        if other:
            log(f"  ignoring {other} event(s) not from the {season} season")
        events = [e for e in events if e["season"] == season]

    def find_event(g):
        keys = {norm(g.get("opponent")), norm(g.get("abbr"))} - {""}
        # A bowl can be a rematch: never match one against the regular-season game.
        pool = [e for e in events if e["postseason"] == bool(g.get("postseason"))]
        for e in pool:
            if keys & e["opponent_keys"]:
                return e
        # last resort: ESPN displayName starts with our name ("Utah State Aggies")
        for e in pool:
            if norm(e["opponent_name"]).startswith(norm(g.get("opponent"))):
                return e
        return None

    changed = False

    def setf(g, k, v):
        nonlocal changed
        if v is not None and g.get(k) != v:
            log(f"  {g['id']}: {k} {g.get(k)!r} -> {v!r}")
            g[k] = v; changed = True

    for g in sched["games"]:
        if g.get("bye"):
            continue
        ev = find_event(g)
        if not ev:
            if events:  # ESPN has nothing at all until it publishes the season
                log(f"  {g['id']}: no ESPN match for {g['opponent']!r}")
            continue
        setf(g, "espnId", ev["espnId"])
        setf(g, "tv", ev["tv"])
        setf(g, "result", ev["result"])
        setf(g, "status", ev["status"])
        if g.get("postseason"):
            for k in ("bowl", "city", "zip"):
                setf(g, k, ev[k])
        if ev["timeConfirmed"]:
            setf(g, "date", ev["date"])
            setf(g, "kickoff", ev["kickoff"])
            setf(g, "timeConfirmed", True)
        elif ev["date"] != g.get("date"):
            # Date moved but time still TBD: keep a noon-ish placeholder kickoff.
            setf(g, "date", ev["date"])
            ph = datetime.fromisoformat(ev["date"]).replace(hour=12, minute=30, tzinfo=PT)
            setf(g, "kickoff", ph.isoformat(timespec="minutes"))
        # live block is transient: overwrite/clear every cycle
        if g.get("live") != ev["live"]:
            g["live"] = ev["live"]; changed = True

    # Postseason: ESPN may add a bowl/CFP event that doesn't match any seed game.
    # Append it (matched on espnId so we never duplicate across cycles).
    known_ids = {g.get("espnId") for g in sched["games"] if g.get("espnId")}
    for ev in events:
        if ev["espnId"] in known_ids:
            continue
        # Usually the bowl; a regular-season one means the slate changed after we seeded it.
        gid = ("bowl-" if ev["postseason"] else "added-") + (slugify(ev["opponent"]) or ev["espnId"] or "game")
        log(f"  game added: {gid} vs {ev['opponent_name']}")
        sched["games"].append({
            "id": gid,
            "opponent": ev["opponent"],
            "abbr": ev["abbr"],
            "date": ev["date"],
            "kickoff": ev["kickoff"],
            "home": ev["home"],
            "neutral": ev["neutral"],
            "tv": ev["tv"],
            "result": ev["result"],
            "rivalry": None,
            "timeConfirmed": ev["timeConfirmed"],
            "status": ev["status"],
            "espnId": ev["espnId"],
            "postseason": ev["postseason"],
            "bowl": ev["bowl"],
            "city": ev["city"],
            "zip": ev["zip"],
        })
        known_ids.add(ev["espnId"])
        changed = True

    # Next season is seeded before the Big Ten sets dates: undated games sit at the end
    # and slot into place as ESPN dates them.
    ordered = sorted(sched["games"], key=lambda g: g.get("date") or "9999")
    if ordered != sched["games"]:
        sched["games"] = ordered; changed = True

    # AP/curated rank and W-L record, surfaced at the top level for the UI.
    # No events for our season means no news, not "unranked".
    rank = current_rank(events) if events else sched.get("rank")
    if sched.get("rank") != rank:
        sched["rank"] = rank; changed = True
    record = compute_record(sched["games"])
    if sched.get("record") != record:
        sched["record"] = record; changed = True

    sched.pop("sync_error", None)
    sched["updated"] = datetime.now(timezone.utc).isoformat()
    return sched, changed


def game_is_hot(sched, now=None):
    """True if any game is within [kickoff-1h, kickoff+5h] or ESPN says in-progress."""
    now = now or datetime.now(timezone.utc)
    for g in sched.get("games", []):
        if g.get("bye"):
            continue
        if g.get("status") == "in":
            return True
        try:
            k = datetime.fromisoformat(g["kickoff"])
        except (ValueError, KeyError, TypeError):
            continue
        if k - timedelta(hours=1) <= now <= k + timedelta(hours=5) and g.get("status") != "post":
            return True
    return False


def locate(g):
    """(lat, lon) for a game's stadium, or None if we can't tell. ESPN calls one
    side "home" even at a neutral site, so never assume Seattle for those."""
    if not g.get("neutral"):
        return (HOME_LAT, HOME_LON)
    if not g.get("zip"):
        return None
    hits = fetch_json(GEOCODE + urllib.parse.quote(str(g["zip"]))).get("results") or []
    hit = next((h for h in hits if h.get("country_code") == "US"), None)
    return (hit["latitude"], hit["longitude"]) if hit else None


def fetch_weather(sched):
    """Gameday forecast for home and neutral-site games within the next 7 days."""
    today = datetime.now(PT).date()
    out = {"games": {}, "updated": datetime.now(timezone.utc).isoformat()}
    targets = []
    for g in sched["games"]:
        if g.get("bye") or not (g.get("home") or g.get("neutral")):
            continue
        try:
            gd = date.fromisoformat(g["date"])
        except (ValueError, KeyError, TypeError):  # no date yet
            continue
        if today <= gd <= today + timedelta(days=7):
            targets.append((g, gd))
    for g, gd in targets:
        gid = g["id"]
        try:
            loc = locate(g)
            if not loc:
                log("no location for", gid, "- skipping weather")
                continue
            url = ("https://api.open-meteo.com/v1/forecast"
                   f"?latitude={loc[0]}&longitude={loc[1]}"
                   "&daily=temperature_2m_max,temperature_2m_min,weathercode"
                   "&temperature_unit=fahrenheit&timezone=auto"
                   f"&start_date={gd}&end_date={gd}")
            w = fetch_json(url)["daily"]
            out["games"][gid] = {
                "tempHi": round(w["temperature_2m_max"][0]),
                "tempLo": round(w["temperature_2m_min"][0]),
                "summary": WX.get(w["weathercode"][0], "weather happening"),
            }
        except Exception as e:  # weather is garnish; never fatal
            log("weather fetch failed for", gid, e)
    return out


def fetch_oregon():
    """Oregon's season, record, AP rank, and every loss — for maximum shade.
    Non-fatal on failure: caller keeps the last good oregon.json."""
    try:
        events = fetch_events(ESPN_OREGON, OREGON_TEAM_ID)
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        log("Oregon ESPN fetch failed (keeping last good data):", e)
        return None
    events.sort(key=lambda e: (e["date"], e["kickoff"] or ""))
    log(f"ESPN returned {len(events)} Oregon events")

    games = [{
        "opponent": e["opponent"],
        "abbr": e["abbr"],
        "date": e["date"],
        "kickoff": e["kickoff"],
        "home": e["home"],
        "status": e["status"],
        "result": e["result"],
        "live": e["live"],
    } for e in events]

    losses = [{"opponent": g["opponent"], "abbr": g["abbr"], "score": g["result"], "date": g["date"]}
              for g in games if g.get("result") and g["result"].startswith("L")]

    rank = current_rank(events)

    return {
        "updated": datetime.now(timezone.utc).isoformat(),
        "record": compute_record(games),
        "rank": rank,
        "losses": losses,
        "last_loss": losses[-1] if losses else None,
        "next": next((g for g in games if g.get("status") != "post"), None),
        "games": games,
    }


# --- liveness notification (ntfy) ---------------------------------------------
# The ESPN sync was silently 403ing for the whole 2026 preseason; the UI's ⚠️ only
# helps if someone opens the page. Post to ntfy once when the last GOOD sync is
# older than STALE_ALERT_HOURS, and once more when it recovers. Disabled unless
# NTFY_URL is set. `python update.py --test-notify` sends a test message.
NTFY_URL = os.environ.get("NTFY_URL", "").strip()
STALE_ALERT_HOURS = float(os.environ.get("STALE_ALERT_HOURS", "6"))
NOTIFY_STATE = os.path.join(DATA_DIR, "notify.json")


def ntfy_post(url, title, body, priority="high", tags="rotating_light"):
    # HTTP headers are latin-1: no emoji in Title. ntfy renders `tags` as emoji instead.
    title = title.encode("ascii", "ignore").decode()
    req = urllib.request.Request(url, data=body.encode(), method="POST", headers={
        "Title": title, "Priority": priority, "Tags": tags, "Content-Type": "text/plain"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


class Notifier:
    """Stateful stale/recovered alerting. `post` and `clock` are injectable for tests."""

    def __init__(self, url=NTFY_URL, hours=STALE_ALERT_HOURS, state_path=NOTIFY_STATE,
                 post=ntfy_post, clock=None):
        self.url, self.hours, self.state_path = url, hours, state_path
        self.post, self.clock = post, (clock or (lambda: datetime.now(timezone.utc)))
        self.state = {"alerted": False, "alerted_at": None}
        try:
            self.state.update(json.load(open(state_path)))
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            write_atomic(self.state_path, self.state)
        except OSError as e:
            log("notify state not saved:", e)

    def _send(self, title, body, **kw):
        if not self.url:
            return False
        try:
            self.post(self.url, title, body, **kw)
            log("ntfy sent:", title)
            return True
        except Exception as e:  # noqa: BLE001 — alerting must never break the loop
            log("ntfy send failed:", e)
            return False

    def check(self, sched):
        """Call after every cycle with the schedule as written."""
        if not self.url or not sched or not sched.get("updated"):
            return
        try:
            last_ok = datetime.fromisoformat(sched["updated"])
        except ValueError:
            return
        age_h = (self.clock() - last_ok).total_seconds() / 3600
        stale = age_h >= self.hours
        if stale and not self.state["alerted"]:
            err = sched.get("sync_error") or "no error recorded (updater may have been down)"
            if self._send("DawgHaus: ESPN sync is stale",
                          f"No good sync for {age_h:.0f}h (last {last_ok:%Y-%m-%d %H:%M} UTC).\n"
                          f"Last error: {err}\nScores/kickoffs on the site may be wrong."):
                self.state = {"alerted": True, "alerted_at": self.clock().isoformat()}
                self._save()
        elif not stale and self.state["alerted"]:
            if self._send("DawgHaus: ESPN sync recovered",
                          f"Synced {age_h * 60:.0f} min ago. Back to normal.",
                          priority="default", tags="white_check_mark"):
                self.state = {"alerted": False, "alerted_at": None}
                self._save()

    def test(self):
        if not self.url:
            log("NTFY_URL not set; nothing to test"); return False
        return self._send("DawgHaus: test notification",
                          "If you can read this, stale-sync alerts will reach you.",
                          priority="default", tags="dog")


def write_atomic(path, obj):
    tmp = path + ".tmp"
    json.dump(obj, open(tmp, "w"), indent=2)
    os.replace(tmp, path)


def oregon_to_show(new, path):
    """Once ESPN rolls over, Oregon is 0-0 for months. Keep last season (and its last
    loss) on the card until they finish a game."""
    if sum(new["record"].values()):
        return new
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        return new
    return old if sum((old.get("record") or {}).values()) else new


def in_season(sched):
    """A game has been played and another is coming. (The page hides the wire then too.)"""
    done = [g.get("status") in ("in", "post") for g in sched.get("games", []) if not g.get("bye")]
    return any(done) and any(g.get("status") != "post" for g in sched["games"] if not g.get("bye"))


def refresh_wire(sched):
    if in_season(sched):
        return
    try:
        if time.time() - os.path.getmtime(WIRE) < WIRE_INTERVAL:
            return
        with open(WIRE) as f:
            previous = json.load(f)
    except (OSError, ValueError):
        previous = None
    out = wire.build(previous, log=log)
    if out:
        write_atomic(WIRE, out)
        log("wire written: " + ", ".join(f"{len(d['items'])} {side}" for side, d in out.items()))


def run_once(with_weather=True):
    sched, changed = merge_schedule()
    write_atomic(SCHEDULE, sched)
    log("schedule written" + (" (live changes merged)" if changed else " (no schedule changes)"))
    if with_weather:
        wx = fetch_weather(sched)
        write_atomic(WEATHER, wx)
        log(f"weather written for {len(wx['games'])} game(s)")
        try:
            oregon = fetch_oregon()
            if oregon:
                oregon = oregon_to_show(oregon, OREGON)
                write_atomic(OREGON, oregon)
                log(f"oregon written: {oregon['record']['w']}-{oregon['record']['l']}, "
                    f"rank {oregon['rank']}, {len(oregon['losses'])} loss(es)")
        except Exception as e:  # never let Oregon tracking take down the updater
            log("oregon update failed (keeping last good data):", e)
        try:
            refresh_wire(sched)
        except Exception as e:  # headlines must never take down the scores
            log("wire update failed (keeping last good headlines):", e)
    return sched


if __name__ == "__main__":
    if "--test-notify" in sys.argv:
        sys.exit(0 if Notifier().test() else 1)
    if not ensure_schedule():
        log("FATAL: no live schedule at", SCHEDULE, "and no seed at", SEED); sys.exit(1)
    notifier = Notifier()
    log("ntfy alerts " + (f"on (stale after {STALE_ALERT_HOURS:g}h)" if NTFY_URL else "off (NTFY_URL not set)"))
    last_wx = 0.0
    while True:
        hot = False
        try:
            # Weather at most every INTERVAL even while polling fast for scores.
            do_wx = (time.time() - last_wx) >= INTERVAL
            sched = run_once(with_weather=do_wx)
            if do_wx: last_wx = time.time()
            hot = game_is_hot(sched)
            notifier.check(sched)
        except Exception as e:  # noqa: BLE001 — never let the loop die
            log("update cycle error:", e)
            try:
                notifier.check(json.load(open(SCHEDULE)))
            except Exception:  # noqa: BLE001
                pass
        nap = LIVE_INTERVAL if hot else INTERVAL
        log(f"sleeping {nap}s" + (" (GAME ON 🔴)" if hot else ""))
        time.sleep(nap)
