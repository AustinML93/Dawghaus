# DawgHaus 🐺💜

A snarky, Husky-themed PWA that counts down the days until **college football** returns and until the **Washington Huskies'** first game — shows the full season slate, a hype meter, gameday weather, and a permanent reminder that we are, and forever will be, the **last Pac-12 Champions**.

> Working name: **DawgHaus**. (If this ever goes public: *Purple Reign*.)

Built to self-host on an OMV server in Docker and expose via a Cloudflare tunnel.

## Features

- ⏳ Dual countdowns: first CFB game (Week 0) + first Husky game (the Apple Cup 🍎).
- 🐺 Full season schedule (undated games included) with per-game countdowns, TV, and auto W/L once games finish.
- 🏆 **Forever Pac-12 Champions** banner (2023 — the last one ever).
- ☠️ "Days since we beat Oregon" counter (reset 2026-11-28: 33-27, in Eugene).
- 🔥 Hype meter that fills as kickoff approaches.
- 🌦️ Gameday weather for home and neutral-site games (auto-pulled within 7 days of kickoff).
- 📣 Installable PWA + one-tap share so your buddies can add it to their home screens.
- 😈 Full-degenerate snark engine, rotating daily.
- 🗑️ Trash Talk of the Day + a "generate more disrespect" button (Oregon-weighted, naturally).
- 🎺 Fight Song button — plays your own `web/audio/fight-song.mp3` if present (Bow Down to
  Washington is public domain, 1915), else a synthesized brass fanfare. Works offline.
- 📡 Offseason Wire: Husky portal and big-news headlines, plus a Duck Wire that only carries Oregon's bad news.
  Hides itself once games start.
- 🌗 Light/dark Husky themes (cream + purple + gold, or deep purple), saved per device.

**Live:** https://github.com/AustinML93/Dawghaus · runs on OMV port **1889** (UW's first-ever game, 1889).

## Architecture

Three tiny containers, no build step:

- **web** — `nginx:alpine` serving the static PWA in `web/` plus the JSON in `data/`.
- **api** — `python:3.12-alpine` running `api/server.py`: the shared siren counter and watch-spot votes.
- **updater** — `python:3.12-alpine` running `updater/update.py` on a loop. It pulls the
  live UW schedule from ESPN's free API and merges kickoff times / TV / scores onto the
  hand-written schedule (`seed/schedule.json`), and fetches gameday weather from Open-Meteo. **No API keys.**

The seeded schedule means the app works immediately; ESPN fills in exact kickoff times and
TV networks automatically as they're announced (which, per your note, won't be much until the
season nears).

## Run it locally

```bash
docker compose up -d
```

Then open `http://<server>:1889`.

## Deploy to OMV (standard pattern)

Cloned at `/srv/dev-disk-by-uuid-5c291e74-2a76-4eb0-924b-7bf8f9eca72c/compose/dawghaus`
on the OMV box (`deploy@192.168.1.200`, reached via the `ssh omv` alias). To ship updates:

```bash
ssh omv
cd /srv/dev-disk-by-uuid-.../compose/dawghaus
./deploy.sh        # git pull, pull images, recreate
```

Live state in `data/` is not in git and `deploy.sh` never touches it, so it's safe to re-run. It stops if tracked
files were edited on the server.

## Cloudflare tunnel

OMV already runs a `cloudflared` container. Add a public hostname in the Cloudflare
dashboard (Zero Trust → Tunnels → Public Hostnames) pointing at `http://localhost:1889`,
or add to the tunnel config:

```yaml
ingress:
  - hostname: dawghaus.example.com
    service: http://localhost:1889
  - service: http_status:404
```

### Tuning

- `UPDATE_INTERVAL` (in `docker-compose.yml`) — refresh cadence in seconds. Default 30 min;
  it drops to `LIVE_INTERVAL` (2 min) by itself around a game.

## Editing the schedule / data

The hand-written schedule is `seed/schedule.json`. The updater copies it to `data/schedule.json` (live, not in git) on
first run, and again when `season` goes up, keeping the old season as `data/schedule-<season>.json`:

- `oregon_last_win` — date of the last win over Oregon (seeded `2026-11-28`, 33-27 in Eugene; a win in this season's results takes over).
- `cfb_opener.date` — Week 0 kickoff used for the CFB countdown.
- `games[]` — opponent, date (`null` if not announced yet), `home`, `tv`, `result`, and `rivalry` (`apple-cup` / `oregon`).

The updater overwrites `kickoff`, `tv`, `result`, and `timeConfirmed` from ESPN; the rest is yours.

## Snark

Edit `web/js/snark.js`. Tiers scale by days remaining; `OPP` holds opponent-specific burns
(Oregon and the Apple Cup get special treatment). Lines rotate once per calendar day.

## Icons

Regenerate the purple-and-gold "W" icons (pure stdlib, no PIL):

```bash
python3 web/icons/generate_icons.py
```

Go Dawgs. 🐺
