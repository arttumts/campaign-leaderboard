// The site's small server (Cloudflare Workers, api.tmpoints.com): a visitor's press on the refresh button of a map's page
// fetches the map's top 100 from Nadeo right away. The page can't do it itself, as the login would show to everyone.
//
//   GET  /map/<mapUid>?since=<unix time>   the times fetched last, if they're newer than that (204 if not); asks Nadeo nothing
//   POST /map/<mapUid>                     fetches them now, or gives the ones fetched less than MAP_WAIT ago
//
// Both answer {at, wait, rows: [[player's short id, time in ms, unix time driven or 0], ...]} in rank order; `wait` = seconds until the
// map can be fetched again. An error is {error: "busy" | "limit" | "nadeo" | "unknown map" | "setup"} with a matching status.
//
// The load on Nadeo (the limits are the owner's, 31.12.2026): a map once in MAP_WAIT, DAY_CAP presses a day in all, IP_HOUR an hour and IP_DAY a
// day for one visitor. A press makes two requests, REQUEST_GAP apart, and the next press starts PRESS_GAP after them, with at most QUEUE_MAX going
// or waiting. When Nadeo is in trouble, nothing for REST seconds. One Durable Object (Hub) handles every press, so the limits hold across the whole world.
//
// It is also the clock of the site's runs: it starts "Update points" on GitHub at the scheduled minute (startRun), as GitHub's own schedule is
// often hours late or leaves runs out. If it can't, GitHub's schedule steps in (.github/workflows/backup-timer.yml).
import { DurableObject } from "cloudflare:workers";

const MAP_WAIT = 1800, DAY_CAP = 500, IP_HOUR = 10, IP_DAY = 30, REQUEST_GAP = 1500, PRESS_GAP = 10000, QUEUE_MAX = 4, REST = 600;
const AGENT = "tmpoints.com map refresh (github.com/arttumts/campaign-leaderboard)";
const SETS = ["", "discovery/", "training/", "learn/"];
const REPO = "arttumts/campaign-leaderboard", RETRY = [20, 60, 180];
const ORIGINS = /^(https:\/\/(www\.)?tmpoints\.com|http:\/\/localhost:\d+)$/;

const now = () => Math.floor(Date.now() / 1000);
const sleep = ms => new Promise(r => setTimeout(r, ms));
// a visitor's address; of an IPv6 one only the network's part (/64), as every device there has countless addresses of its own
function network(ip) {
  if (!ip.includes(":") || ip.includes(".")) return ip;
  const [a, b] = ip.split("::").map(x => x.split(":").filter(Boolean));
  return [...a, ...(b ? Array(Math.max(0, 8 - a.length - b.length)).fill("0") : []), ...(b || [])].slice(0, 4).map(g => parseInt(g, 16)).join(":");
}
class Refused extends Error { constructor(code, status) { super(code); this.status = status; } }

export class Hub extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec("CREATE TABLE IF NOT EXISTS maps (uid TEXT PRIMARY KEY, id TEXT NOT NULL, at INTEGER NOT NULL DEFAULT 0, rows TEXT)");
    this.sql.exec("CREATE TABLE IF NOT EXISTS kept (k TEXT PRIMARY KEY, v TEXT NOT NULL, until INTEGER NOT NULL)");
    this.going = new Map(); this.line = Promise.resolve(); this.waiting = 0; this.last = 0;
  }
  kept(k) { return this.sql.exec("SELECT v FROM kept WHERE k = ? AND until > ?", k, now()).toArray()[0]?.v; }
  keep(k, v, until) { this.sql.exec("INSERT OR REPLACE INTO kept VALUES (?, ?, ?)", k, String(v), until); }
  map(uid) { return this.sql.exec("SELECT id, at, rows FROM maps WHERE uid = ?", uid).toArray()[0]; }
  answer(m) { return { at: m.at, wait: Math.max(0, m.at + MAP_WAIT - now()), rows: JSON.parse(m.rows) }; }

  // only the site's own maps: their ids come from its data, asked again (at most every ten minutes) when a map isn't known
  async known(uid) {
    let m = this.map(uid);
    if (m || this.kept("asked")) return m;
    this.keep("asked", 1, now() + 600);
    for (const s of SETS) {
      const r = await fetch(`${this.env.SITE}/data/${s}meta.json`, { headers: { "User-Agent": AGENT } });
      if (!r.ok) { await r.body?.cancel(); continue; }
      for (const x of (await r.json()).maps) if (x.uid && x.mid) this.sql.exec("INSERT INTO maps (uid, id) VALUES (?, ?) ON CONFLICT (uid) DO UPDATE SET id = excluded.id", x.uid, x.mid);
    }
    return this.map(uid);
  }

  async newer(uid, since) { const m = this.map(uid); return m?.rows && m.at > since ? this.answer(m) : null; }

  async refresh(uid, ip) {
    try {
      const m = await this.known(uid);
      if (!m) throw new Refused("unknown map", 404);
      if (m.rows && m.at + MAP_WAIT > now()) return this.answer(m);
      const who = await this.visitor(ip);
      if (!this.going.has(uid)) {          // two visitors at once: one fetch, both get its times
        this.count(who);
        this.going.set(uid, this.press(uid, m.id).finally(() => this.going.delete(uid)));
      }
      await this.going.get(uid);
      return this.answer(this.map(uid));
    } catch (e) {
      if (!(e instanceof Refused)) console.error(e);
      return { error: e instanceof Refused ? e.message : "nadeo", status: e instanceof Refused ? e.status : 502 };
    }
  }

  // a visitor's mark for the day: made of their address and a random word that is new every day, so the address itself isn't saved anywhere
  async visitor(ip) {
    const day = Math.floor(now() / 86400), k = "salt" + day;
    if (!this.kept(k)) this.keep(k, crypto.randomUUID(), (day + 1) * 86400);
    const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(this.kept(k) + network(ip)));
    return [...new Uint8Array(h)].slice(0, 8).map(b => b.toString(16).padStart(2, "0")).join("");
  }

  // the limits; everything is in the storage, as the memory is emptied whenever nobody has pressed for a while
  count(who) {
    if (!this.env.NADEO_LOGIN || !this.env.NADEO_PASSWORD) throw new Refused("setup", 503);
    if (this.waiting >= QUEUE_MAX || this.kept("rest")) throw new Refused("busy", 503);
    const day = Math.floor(now() / 86400), hour = Math.floor(now() / 3600);
    const all = [["day" + day, DAY_CAP, (day + 1) * 86400], [`d${day} ${who}`, IP_DAY, (day + 1) * 86400], [`h${hour} ${who}`, IP_HOUR, (hour + 1) * 3600]]
      .map(([k, cap, until]) => ({ k, cap, until, n: +(this.kept(k) || 0) }));
    if (all.some(x => x.n >= x.cap)) throw new Refused("limit", 429);
    this.sql.exec("DELETE FROM kept WHERE until <= ?", now());
    for (const x of all) this.keep(x.k, x.n + 1, x.until);
  }

  // one press at a time, PRESS_GAP after the last one's requests
  press(uid, id) {
    this.waiting++;
    const p = this.line.then(async () => {
      await sleep(Math.max(0, this.last + +(this.env.PRESS_GAP || PRESS_GAP) - Date.now()));          // env: the tests don't wait that long
      if (this.kept("rest")) throw new Refused("busy", 503);
      await this.load(uid, id);
    });
    this.line = p.catch(() => {}).then(() => { this.waiting--; });
    return p;
  }

  async load(uid, id) {
    const d = await this.nadeo("NadeoLiveServices", `${this.env.LIVE}/api/token/leaderboard/group/Personal_Best/map/${uid}/top?onlyWorld=true&length=100&offset=0`);
    const top = (d.tops?.[0]?.top || []).filter(t => t.accountId && t.score > 0).sort((a, b) => a.position - b.position);
    if (!top.length) throw new Error("an empty leaderboard: " + uid);          // never replaces saved times
    const at = now(), when = new Map();
    try {          // the dates are an extra: the times are good without them
      const q = `accountIdList=${top.map(t => t.accountId).join(",")}&mapId=${id}`;
      for (const r of await this.nadeo("NadeoServices", `${this.env.CORE}/v2/mapRecords/by-account/?${q}`)) when.set(r.accountId, [r.recordScore?.time, Math.floor(Date.parse(r.timestamp) / 1000)]);
    } catch (e) { console.error("dates:", e.message); }
    const rows = top.map(t => { const w = when.get(t.accountId); return [t.accountId.replaceAll("-", "").slice(0, 10), t.score, w && w[0] === t.score && w[1] || 0]; });
    this.sql.exec("UPDATE maps SET at = ?, rows = ? WHERE uid = ?", at, JSON.stringify(rows), uid);
  }

  // a request to Nadeo, REQUEST_GAP after the one before it; a token that is no longer good is asked again once
  async nadeo(audience, url) {
    let r;
    for (const again of [false, true]) {
      const token = await this.token(audience, again);
      await sleep(Math.max(0, this.last + REQUEST_GAP - Date.now())); this.last = Date.now();
      r = await fetch(url, { headers: { Authorization: `nadeo_v1 t=${token}`, "User-Agent": AGENT }, signal: AbortSignal.timeout(20000) });
      if (r.status !== 401) break;
      await r.body?.cancel();
    }
    if (!r.ok) { await r.body?.cancel(); if (r.status === 429 || r.status >= 500) this.keep("rest", 1, now() + REST); throw new Error(`Nadeo answered ${r.status}`); }
    return r.json();
  }

  async token(audience, again) {
    const had = !again && this.kept(audience);
    if (had) return had;
    const login = btoa(`${this.env.NADEO_LOGIN.trim()}:${this.env.NADEO_PASSWORD.trim()}`);
    const r = await fetch(`${this.env.CORE}/v2/authentication/token/basic`, { method: "POST", signal: AbortSignal.timeout(20000),
      headers: { Authorization: `Basic ${login}`, "Content-Type": "application/json", "User-Agent": AGENT }, body: JSON.stringify({ audience }) });
    if (!r.ok) { await r.body?.cancel(); throw new Error(`Nadeo's login answered ${r.status}`); }
    const t = (await r.json()).accessToken;
    this.keep(audience, t, now() + 50 * 60);          // a token is good for an hour
    return t;
  }
}

// what is due at a moment of the crons in wrangler.jsonc (UTC): every hour at :07 the current campaign, at 00:17 the nightly run (not on
// Mondays, which the weekly one takes care of) and on Sundays at 22:17 the weekly one
function due(time) {
  const d = new Date(time), h = d.getUTCHours(), day = d.getUTCDay();
  return d.getUTCMinutes() < 17 ? "hourly" : h === 0 && day !== 1 ? "daily" : h === 22 && day === 0 ? "weekly" : "";
}
// starts a run; an hourly one only when none is going or waiting (a long run fetches the same, and a waiting deploy would be dropped)
async function startRun(env, mode) {
  if (!mode) return "nothing due";
  if (!env.GITHUB_KEY) return "no GITHUB_KEY";
  const began = Date.now() - 60000, wait = +(env.RETRY_MS || 1000);          // env: the tests don't wait that long
  const ask = async (path, more) => { const r = await fetch(`${env.GITHUB}/repos/${REPO}/actions/workflows/update.yml/${path}`, { ...more, signal: AbortSignal.timeout(20000),
    headers: { Authorization: `Bearer ${env.GITHUB_KEY.trim()}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": AGENT } });
    if (r.ok) return r; await r.body?.cancel(); throw new Error(`GitHub answered ${r.status}`); };
  for (let i = 0; ; i++) try {
    const runs = (await (await ask("runs?per_page=10")).json()).workflow_runs;
    if (runs.some(x => Date.parse(x.created_at) >= began && x.display_title.includes(mode))) return "already started";
    if (mode === "hourly" && runs.some(x => x.status !== "completed")) return "another run is going";
    await (await ask("dispatches", { method: "POST", body: JSON.stringify({ ref: "main", inputs: { mode, timer: "true" } }) })).body?.cancel();
    return "started";
  } catch (e) { if (i === RETRY.length) throw e; console.error(e.message); await sleep(RETRY[i] * wait); }
}

export default {
  async scheduled(c, env) { const mode = due(c.scheduledTime); console.log(mode, await startRun(env, mode)); },
  async fetch(req, env) {
    const url = new URL(req.url), origin = req.headers.get("Origin") || "", ours = ORIGINS.test(origin);
    const say = (status, body) => new Response(body && JSON.stringify(body), { status, headers: { "Cache-Control": "no-store", Vary: "Origin",
      ...(body && { "Content-Type": "application/json" }), ...(ours && { "Access-Control-Allow-Origin": origin }) } });
    const uid = url.pathname.match(/^\/map\/([A-Za-z0-9_-]{20,30})$/)?.[1];
    if (!uid) return say(404, { error: "not found" });
    const hub = env.HUB.get(env.HUB.idFromName("hub"));
    if (req.method === "GET") { const d = await hub.newer(uid, +url.searchParams.get("since") || 0); return d ? say(200, d) : say(204); }
    if (req.method !== "POST") return say(405, { error: "not found" });
    if (!ours) return say(403, { error: "not found" });          // the button is on the site only
    const { status = 200, ...d } = await hub.refresh(uid, req.headers.get("CF-Connecting-IP") || "");
    return say(status, d);
  },
};
