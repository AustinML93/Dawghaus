/* The Offseason Wire: headlines from /data/wire.json (see updater/wire.py).
 * Our lines follow the ducks.js house rules. Headlines belong to their publishers and
 * are outside text: textContent only, http(s) links only. */
const WIRE = (() => {
  const PORTAL_LINES = [
    "The portal is open. Do not look directly into it.",
    "Roster management is just fantasy football with real feelings.",
    "Refreshing this will not bring anybody back. Refresh it anyway.",
    "Everyone is entering the portal. I might enter the portal.",
    "Trust the process. We have no idea what the process is.",
    "Thanks for the memories to everyone leaving. To everyone arriving: bark.",
  ];
  const NEWS_LINES = [
    "Actual news. In the offseason. Savor it.",
    "Something happened. Overreact accordingly.",
    "Reading too much into this is the whole point.",
    "It's not football, but it's football-adjacent, and we're starving.",
  ];
  const QUIET_LINES = [
    "Nothing. Not a peep. Go outside.",
    "No news. Watch the Oregon game again. You know the one.",
    "The wire is silent. So is Eugene's trophy case.",
  ];
  const DUCK_LINES = [
    "The Ducks fly together, mostly toward the portal.",
    "Thoughts and prayers to the swoosh.",
    "Migration season came early.",
    "Have they tried another uniform?",
  ];
  const DUCK_QUIET = [
    "No fresh misery in Eugene. We'll keep checking.",
    "Oregon had a quiet week. Suspicious.",
  ];

  let data = null;
  const daily = (lines) => lines[Math.floor(Date.now() / 86400000) % lines.length];

  function ago(iso) {
    const h = (Date.now() - new Date(iso)) / 3600000;
    return h < 1 ? "just now" : h < 24 ? `${Math.floor(h)}h ago` : h < 48 ? "yesterday" : `${Math.floor(h / 24)} days ago`;
  }

  async function load() {
    try {
      const r = await fetch("/data/wire.json", { cache: "no-store" });
      if (r.ok) data = await r.json();
    } catch (_) { /* the wire is garnish */ }
  }

  function fill(list, items, duck) {
    list.textContent = "";
    items.filter(i => /^https?:\/\//.test(i.url)).forEach(i => {
      const li = document.createElement("li"), a = document.createElement("a");
      a.href = i.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      const title = document.createElement("span"); title.className = "wire-title"; title.textContent = i.title;
      const meta = document.createElement("span"); meta.className = "wire-meta";
      if (!duck) {
        const tag = document.createElement("b"); tag.textContent = i.tag === "portal" ? "🌀 PORTAL" : "🚨 BIG NEWS";
        meta.append(tag, " · ");
      }
      meta.append(`${i.source} · ${ago(i.at)}`);
      a.append(title, meta); li.append(a); list.append(li);
    });
  }

  function render(show) {
    const card = $("wireCard");
    card.hidden = !(show && data && data.uw && data.ducks);
    if (card.hidden) return;
    const uw = data.uw.items || [], ducks = data.ducks.items || [];
    fill($("wireList"), uw, false);
    fill($("wireDuckList"), ducks, true);
    $("wireLine").textContent = daily(!uw.length ? QUIET_LINES : uw[0].tag === "portal" ? PORTAL_LINES : NEWS_LINES);
    $("wireDuckLine").textContent = daily(ducks.length ? DUCK_LINES : DUCK_QUIET);
    // Show the older of the two checks: one dead side must not hide behind the other.
    const checks = [data.uw.checked, data.ducks.checked];
    const oldest = checks.includes(null) ? null : checks.sort()[0];
    const stale = !oldest || Date.now() - new Date(oldest) > 86400000;
    $("wireAge").textContent = stale
      ? `⚠️ The wire is down${oldest ? `, last checked ${ago(oldest)}` : ""}. These may be old.`
      : `Wire checked ${ago(oldest)}`;
    $("wireAge").classList.toggle("stale", stale);
  }

  return { load, render };
})();
