# DawgHaus — Backlog / Ideas

_Repo-scoped backlog. Cross-cutting family and homelab initiatives live in `~/Developer/Projects/agent-backlog/projects/`; see `~/Developer/Projects/CLAUDE.md` for the split._

Product direction (agreed 2026-09-04): a **gameday toy for the Huskies group chat**. Prefer
features that live in the during-game or post-game moment. No logins, minimal state.

## Next up (ordered by leverage)
1. **2027 hype mode** — back to the preseason look: two countdowns and the long hype ramp.
   - Year trap fixed 2026-12-26: the updater ignores events from any season but the schedule's own, so a 2027
     seed can ship before ESPN rolls over (every game logs "no ESPN match" until then; that is expected).
   - Write the 2027 `seed/schedule.json` and set `season: 2027`; the updater archives 2026 by itself. Set
     `oregon_last_win` to `2026-11-28`, or the counter falls back to 2023.
   - Confirm dates with UW. fbschedules.com reports Apple Cup in Pullman Aug 28 and Portland State at home
     Sept 11. ESPN had no 2027 games as of 2026-12-22.
   - Copy: "The 2026 Slate" in `index.html`, `OPP` burns in `snark.js` (Oregon is "The finale. In Eugene."),
     README features. Decide whether the siren "this season" total resets.
2. **UX refresh** (Mike, 2026-12-26) — scope not set yet. Start by getting from Mike what bugs him and which
   phone moments matter most, then screenshot the current site (light + dark, phone size) and agree on a direction
   before any code. Known problem: in light theme the purple hero card's text and Duck Watch are nearly unreadable
   (seen 2026-12-26). Best done in the offseason, alongside or just before hype mode, since both rework the hero.
3. **Offseason calendar** — add signing day, spring game, NFL draft and fall camp to the wire card, with a mini-countdown
   to the next one. Pairs with hype mode.
4. **"Who's actually coming?"** — extend the Where We Watching card with In / Maybe / Couch
   and a meetup time, so five people get a headcount instead of an anonymous tally.
   Reuses `/api/watch` (one record per voter id per game).
5. **Cope button** — loss-day emergency button: one tap, a cope line, maybe a sad trombone.
   Trivial once the lines exist.
6. **Crew quote bank** — seed the crew's actual lines into the trash-talk generator.
   *Blocked on Mike sending the lines.*
7. **Postgame mood tint** — the 72h gloat/cope window already changes the headline and
   share text; add a subtle win/loss body tint so the mood is visible at a glance
   (like the Oregon-week green and the gameday class).

## Cleanup
- **Delete by 2027-03-01, on OMV:** `~/dawghaus-data-backup-2026-12-22` and `-23`, and the old `git stash` entries
  in the dawghaus checkout. Siren counts were already recovered; older watch votes in the stashes were not.

## Held (decided, not building for now)
- **Score-prediction poll** — nickname + both scores, lock at confirmed kickoff, season
  leaderboard. Dropped 2026-09-04 as off-track; Codex re-pitched it 2026-09-12 and it's
  the strongest of the held ideas. Mike: hold for now.
- **Road-trip / away-game roll call** — one or two decisions a year; a group-chat
  one-liner, not a feature. Bowl-week "blood pact" roll call could ride on the watch card.
- **Soundboard card** — parked 2026-06-24 in favor of the floating siren button; revisit
  only if we add more sounds.

## Shipped (so nobody re-proposes it)
- 2026-12-23: live data out of git; `deploy.sh` no longer stashes; updater rebuilds a season from ESPN.
- 2026-12-22: bowl-day fixes (Oregon win counter, Oregon record, neutral-site weather/share cards, bowl ending).
- 2026-09-27: post-game gloat/cope lines hold still per page load (were rerolling every
  second); `web` container excluded from WUD.
- 2026-09-19: share card live mode (score, quarter, clock); PWA self-reloads onto a new
  service worker (no more Force-stop on Android).
- 2026-09-12 (evening): live scores via the ESPN summary endpoint (schedule feed is null
  in-game); **liveness alert** to ntfy `omv-alerts` when the sync is stale >6h, plus recovery.
- 2026-09-12: Codex review fixes (API bypasses the SW cache, LIVE instead of "0", date-only
  TBD countdowns, honest rank fallback, Leading/Deadlock vote lines with save feedback);
  freshness stamp on the hero card; folded earlier results in the slate.
- 2026-09-04: in-season mode (live scoreboard, FINAL/W-L, TV, adaptive polling, Record
  card, weekly hype meter, gloat/cope, Oregon-week takeover, Duck Watch, AP ranks, bowl
  auto-append), shared siren counter (`api/server.py`, `/api/siren`), shareable score
  card (`web/js/sharecard.js`, canvas PNG → share sheet; this is the "shareable countdown
  image"), Where We Watching? vote card (`/api/watch`).
